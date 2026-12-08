use std::sync::Arc;

use serde_json::{json, Value};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use crate::{
    channel::{DeviceClient, Dispatch, POLL_INTERVAL, PolicySnapshot},
    error::{WbError, WbResult},
    executor::{Cancellation, Executor},
    identity::unix_now,
    policy::{self, EffectivePolicy, Voucher},
};

pub(crate) async fn run(
    client: &DeviceClient, token: &str, cancellation: &Cancellation, executor: &Arc<Executor>,
) -> WbResult<()> {
    while !cancellation.cancelled() {
        poll(client, token, executor, cancellation).await?;
        tokio::select! {
            biased;
            _ = cancellation.wait() => return Ok(()),
            _ = tokio::time::sleep(POLL_INTERVAL) => {}
        }
    }
    Ok(())
}

async fn poll(client: &DeviceClient, token: &str, executor: &Arc<Executor>, cancellation: &Cancellation) -> WbResult<()> {
    tokio::select! {
        biased;
        _ = cancellation.wait() => return Ok(()),
        response = client.policy(token) => { response?; }
    }
    let mut cursor = 0;
    // Bound each cycle so that new submissions cannot delay the next policy polling indefinitely.
    for _ in 0..10 {
        let batch = tokio::select! {
            biased;
            _ = cancellation.wait() => return Ok(()),
            response = client.pending(token, cursor) => response?,
        };
        if batch.is_empty() {
            break;
        }
        for dispatch in batch {
            cursor = dispatch.device_seq;
            let result = process(client, token, dispatch, executor.clone(), cancellation.clone()).await;
            if let Err(error) = result {
                // The service may close a task between delivery and the event write. Leave other tasks independent.
                if !matches!(error.code(), "device_task.not_found" | "device_task.policy_denied") && error.status() != 409 {
                    return Err(error);
                }
                log::debug!("任务已变更：{}", error.code());
            }
        }
    }
    Ok(())
}

async fn process(
    client: &DeviceClient, token: &str, dispatch: Dispatch, executor: Arc<Executor>, cancellation: Cancellation,
) -> WbResult<()> {
    let Some((effective, voucher)) = (tokio::select! {
        biased;
        _ = cancellation.wait() => return Ok(()),
        prepared = prepare(client, token, &dispatch, &executor) => prepared?,
    }) else {
        return Ok(());
    };

    let task_id = dispatch.task_id.to_string();
    let worker_cancellation = cancellation.clone();
    let task = Arc::new(dispatch);
    let input = task.clone();
    // Always join this blocking job, including when the supervisor cancels the worker.
    let executed = tokio::task::spawn_blocking(move || executor.execute_cancellable(
        &task_id, input.attempt, &input.action, &input.confirm_level, &input.action_digest,
        &effective, &[], voucher.as_ref(), unix_now(), &worker_cancellation,
    )).await.map_err(|error| WbError::storage("读取执行结果", error))??;

    let outcome = if executed.outcome == "rejected" { "failed" } else { &executed.outcome };
    tokio::select! {
        biased;
        _ = cancellation.wait() => Ok(()),
        response = report(client, token, &task, outcome, executed.payload, executed.reason) => response,
    }
}

async fn prepare(
    client: &DeviceClient, token: &str, dispatch: &Dispatch, executor: &Executor,
) -> WbResult<Option<(EffectivePolicy, Option<Voucher>)>> {
    if dispatch.protocol_version != "1" {
        return Err(WbError::validation("设备任务协议版本不受支持"));
    }
    if let Some(known) = executor.recover(&dispatch.task_id.to_string(), dispatch.attempt, &dispatch.action_digest)? {
        report(client, token, dispatch, &known.outcome, known.payload, known.reason).await?;
        return Ok(None);
    }
    let snapshot = client.policy(token).await?;
    if !within_policy(dispatch, &snapshot) {
        report(client, token, dispatch, "rejected", json!({ "policy_version": snapshot.policy_version }), Some("动作不符合有效策略".into())).await?;
        return Ok(None);
    }

    let effective = EffectivePolicy {
        policy_version: Some(snapshot.policy_version.to_string()),
        allowed_directories: snapshot.policy.allowed_directories,
        offline_allowed: false,
    };
    let preliminary = policy::check(&dispatch.action, &dispatch.confirm_level, &effective, &[], None);
    if !preliminary.allowed && preliminary.reason != "confirmation_required" {
        report(client, token, dispatch, "rejected", json!({ "policy_version": preliminary.policy_version }),
            Some(preliminary.reason)).await?;
        return Ok(None);
    }

    let voucher = if dispatch.confirm_level == "L2" {
        let confirmation = client.confirmation(token, dispatch).await?;
        client.event(token, dispatch, json!({
            "type": "confirmation_required", "attempt": dispatch.attempt, "seq": 1,
            "payload": {"confirmation_id": confirmation.confirmation_id},
        })).await?;
        match confirmation.status.as_str() {
            "pending" => return Ok(None),
            "approved" => Some(Voucher { valid: true, confirmation_id: confirmation.confirmation_id }),
            _ => {
                report(client, token, dispatch, "rejected", json!({}), Some("确认未获批准或已失效".into())).await?;
                return Ok(None);
            }
        }
    } else { None };

    let decision = policy::check(&dispatch.action, &dispatch.confirm_level, &effective, &[], voucher.as_ref());
    if !decision.allowed {
        report(client, token, dispatch, "rejected", json!({ "policy_version": decision.policy_version }), Some(decision.reason)).await?;
        return Ok(None);
    }

    client.event(token, dispatch, json!({ "type": "started", "attempt": dispatch.attempt, "seq": 2 })).await?;
    Ok(Some((effective, voucher)))
}

fn within_policy(dispatch: &Dispatch, snapshot: &PolicySnapshot) -> bool {
    let level = match dispatch.confirm_level.as_str() {
        "L0" => 0, "L1" => 1, "L2" => 2, _ => return false,
    };
    let max_level = match snapshot.policy.max_confirm_level.as_str() {
        "L0" => 0, "L1" => 1, "L2" | "L3" => 2, _ => return false,
    };
    let minimum = match dispatch.action.kind.as_str() {
        "file.read" => 0,
        "file.write" => 1,
        "file.delete" | "command.exec" => 2,
        _ => return false,
    };
    let deadline = OffsetDateTime::parse(&dispatch.expires_at, &Rfc3339);
    minimum <= level && level <= max_level
        && deadline.is_ok_and(|deadline| deadline > OffsetDateTime::now_utc())
        && snapshot.policy.allowed_actions.contains(&dispatch.action.kind)
}

async fn report(
    client: &DeviceClient, token: &str, dispatch: &Dispatch, outcome: &str, mut payload: Value, reason: Option<String>,
) -> WbResult<()> {
    if payload.to_string().len() > 8000 {
        payload = json!({ "evidence": "result_exceeds_transport_limit" });
    }
    client.event(token, dispatch, json!({
        "type": "result", "attempt": dispatch.attempt, "seq": 3, "outcome": outcome,
        "payload": payload, "reason": reason.map(|reason| reason.chars().take(200).collect::<String>()),
    })).await
}
