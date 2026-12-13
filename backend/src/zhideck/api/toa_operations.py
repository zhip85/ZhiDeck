"""Aggregate the app's committed operation with scoped Runtime audit and Langfuse evidence."""

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select

from zhideck import model_secrets
from zhideck.api.app_management import DB, TOA_MOUNT, _visible_mount
from zhideck.errors import ApiError
from zhideck.integrations import toa
from zhideck.integrations.langfuse import TracingError, fetch_observations
from zhideck.models import AuditEvent
from zhideck.models.app_management import AppMount
from zhideck.schemas.toa_operations import (
    OPERATION_ID_PATTERN,
    OperationLookup,
    RuntimeAudit,
    RuntimeAuditDetails,
    RuntimeObservation,
)

router = APIRouter()
RUNTIME_AUDIT_ACTION = "app_call.scene"
TERMINAL = {"completed", "failed", "blocked"}


def _trace_observations(trace_id: str, call_id: str) -> list[RuntimeObservation]:
    observations = fetch_observations(trace_id, summary_only=True)
    if not observations:
        raise TracingError("trace observations unavailable")
    results = []
    for span in observations:
        if span["traceId"] != trace_id:
            raise TracingError("unexpected trace ID")
        results.append(RuntimeObservation(
            observation_id=span["id"],
            trace_id=trace_id,
            call_id=call_id,
            occurred_at=span["startTime"],
            status="error" if span.get("level") == "ERROR" else "ok",
        ))
    return results


@router.get(f"{TOA_MOUNT}/operations/{{operation_id}}")
def read_operation(
    operation_id: str,
    response: Response,
    mount: Annotated[AppMount, Depends(_visible_mount)],
    db: DB,
) -> OperationLookup:
    if not OPERATION_ID_PATTERN.fullmatch(operation_id):
        raise ApiError(422, "toa.invalid_operation_id", "请输入 32 位十六进制操作 ID")
    if mount.institution_id is None or mount.bearer_encrypted is None:
        raise ApiError(404, "toa.not_mounted", "当前企业未绑定 ToA 机构")
    try:
        bearer = model_secrets.decrypt_secret(db, mount.bearer_encrypted)
    except ValueError:
        raise ApiError(503, "toa.bearer_unavailable", "ToA 凭证不可用，请重新配置") from None

    operation = toa.query_operation(mount.institution_id, bearer, operation_id)
    details = AuditEvent.details
    entries = db.execute(
        select(AuditEvent.id, AuditEvent.created_at, details).where(
            AuditEvent.tenant_id == mount.tenant_id,
            AuditEvent.action == RUNTIME_AUDIT_ACTION,
            details["app_id"].as_string() == str(mount.app_id),
            details["correlation_id"].as_string() == operation_id,
        ).order_by(AuditEvent.created_at, AuditEvent.id)
    )
    audit = []
    trace_calls: dict[str, str] = {}
    terminal_calls = set()
    try:
        for event_id, recorded_at, evidence in entries:
            record = RuntimeAuditDetails.model_validate(evidence)
            if recorded_at.tzinfo is None:
                recorded_at = recorded_at.replace(tzinfo=UTC)
            audit.append(RuntimeAudit(
                **record.model_dump(), event_id=event_id, occurred_at=recorded_at,
            ))
            if record.status in TERMINAL:
                terminal_calls.add(record.call_id)
            if record.trace_id:
                if trace_calls.setdefault(record.trace_id, record.call_id) != record.call_id:
                    raise ValueError("trace associated with multiple calls")
        calls = {event.call_id for event in audit}
        expected_calls = {event.call_id for event in operation.events if event.call_id}
        reviewed_calls = {
            event.call_id for event in operation.events if event.event_type == "script_review" and event.call_id
        }
        if expected_calls - calls or reviewed_calls - terminal_calls or terminal_calls - set(trace_calls.values()):
            raise ValueError("missing Runtime evidence")
        traces = [
            span for trace_id, call_id in trace_calls.items() for span in _trace_observations(trace_id, call_id)
        ]
    except (KeyError, TypeError, ValueError, TracingError):
        raise ApiError(502, "toa.runtime_evidence_unavailable", "Runtime 审计或追踪暂不可用，请重试") from None
    response.headers["Cache-Control"] = "no-store"
    return OperationLookup(
        operation_id=operation_id,
        events=operation.events,
        runtime_audit=audit,
        runtime_traces=sorted(traces, key=lambda span: (span.occurred_at, span.observation_id)),
    )
