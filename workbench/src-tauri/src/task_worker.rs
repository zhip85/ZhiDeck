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

pub(crate) async fn run(client: &DeviceClient, token: &str, cancellation: &Cancellation) {
    let executor = Arc::new(Executor::new());
    loop {
        if let Err(error) = poll(client, token, &executor, cancellation).await {
            if error.is_unauthorized() {
                return;
            }
            log::warn!("任务同步中断：{}", error.code());
        }
        tokio::time::sleep(POLL_INTERVAL).await;
    }
}

async fn poll(client: &DeviceClient, token: &str, executor: &Arc<Executor>, cancellation: &Cancellation) -> WbResult<()> {
    // Do not acknowledge dispatch or run work until the device domain supplies its current effective policy.
    if client.policy(token).await?.is_none() {
        return Ok(());
    }
    let mut cursor = 0;
    // Bound each cycle so that new submissions cannot delay the next policy polling indefinitely.
    for _ in 0..10 {
        let batch = client.pending(token, cursor).await?;
        if batch.is_empty() {
            break;
        }
        for dispatch in batch {
            cursor = dispatch.device_seq;
            let result = process(client, token, dispatch, executor.clone(), cancellation.clone()).await;
            if let Err(error) = result {
                // The service may close a task between delivery and the event write. Leave other tasks independent.
                if !matches!(error.status(), 404 | 409) {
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
    if dispatch.protocol_version != "1" {
        return Err(WbError::validation("设备任务协议版本不受支持"));
    }
    let task_id = dispatch.task_id.to_string();
    if let Some(known) = executor.recover(&task_id, dispatch.attempt, &dispatch.action_digest)? {
        return report(client, token, &dispatch, &known.outcome, known.payload, known.reason).await;
    }
    let Some(snapshot) = client.policy(token).await? else { return Ok(()) };
    if !within_policy(&dispatch, &snapshot) {
        return report(client, token, &dispatch, "rejected", json!({ "policy_version": snapshot.policy_version }), Some("动作不符合有效策略".into())).await;
    }

    let voucher = if dispatch.confirm_level == "L2" {
        let confirmation = client.confirmation(token, &dispatch).await?;
        client.event(token, &dispatch, json!({
            "type": "confirmation_required", "attempt": dispatch.attempt, "seq": 1,
            "payload": {"confirmation_id": confirmation.confirmation_id},
        })).await?;
        match confirmation.status.as_str() {
            "pending" => return Ok(()),
            "approved" => Some(Voucher { valid: true, confirmation_id: confirmation.confirmation_id }),
            _ => return report(client, token, &dispatch, "rejected", json!({}), Some("确认未获批准或已失效".into())).await,
        }
    } else { None };

    let effective = EffectivePolicy {
        policy_version: Some(snapshot.policy_version.to_string()),
        allowed_directories: snapshot.policy.allowed_directories,
        offline_allowed: false,
    };
    let decision = policy::check(&dispatch.action, &dispatch.confirm_level, &effective, &[], voucher.as_ref());
    if !decision.allowed {
        return report(client, token, &dispatch, "rejected", json!({ "policy_version": decision.policy_version }), Some(decision.reason)).await;
    }

    client.event(token, &dispatch, json!({ "type": "started", "attempt": dispatch.attempt, "seq": 2 })).await?;
    let task = Arc::new(dispatch);
    let input = task.clone();
    let executed = tokio::task::spawn_blocking(move || executor.execute_cancellable(
        &task_id, input.attempt, &input.action, &input.confirm_level, &input.action_digest,
        &effective, &[], voucher.as_ref(), unix_now(), &cancellation,
    )).await.map_err(|error| WbError::storage("读取执行结果", error))??;

    let outcome = if executed.outcome == "rejected" { "failed" } else { &executed.outcome };
    report(client, token, &task, outcome, executed.payload, executed.reason).await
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
