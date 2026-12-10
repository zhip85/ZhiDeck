from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck.api.assistants import (
    MODEL_ENVIRONMENT,
    _enabled_chat_models,
    _load,
    _visible_statement,
)
from zhideck.api.conventions import ApiError
from zhideck.assistant_versions import live_version
from zhideck.auth import require_csrf
from zhideck.conversations import append_message, console_end_user, start_conversation
from zhideck.db import get_db
from zhideck.entitlements import check_quota, enforce_quota, get_usage_counter
from zhideck.gateway_sync import environment_ready
from zhideck.models import AuditEvent, Membership, Tenant, TenantModelEnvironment, User
from zhideck.models.assistants import Assistant, AssistantVersion
from zhideck.models.conversations import Conversation
from zhideck.models.runtime import Run
from zhideck.rbac import require_tenant_permission
from zhideck.run_confirmation import confirm_run as resolve_confirmation
from zhideck.runtime.dsl import AssistantDSLv1, dsl_from_draft
from zhideck.runtime.errors import RuntimeFailure
from zhideck.runtime.executor import SERVING_TENANT_STATUSES
from zhideck.schemas.runs import ConfirmRunRequest, CreateRunRequest, CreateRunResponse, RunResponse
from zhideck.tenant_access import tenant_access_mode
from zhideck.usage import ensure_environment_active
from zhideck.worker.events import publish_run_event
from zhideck.worker.queue import enqueue

router = APIRouter()

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


def _admit(db: Session, membership: Membership, assistant: Assistant) -> None:
    """Admission checks of PRD 5.5 step 2; raises 409 with a machine readable code."""
    tenant = db.get(Tenant, membership.tenant_id)
    if tenant is None or tenant.status not in SERVING_TENANT_STATUSES or tenant_access_mode(
        tenant.status, membership.role
    ) != "full":
        raise ApiError(409, "runtime.tenant_unavailable", "企业工作区当前不可运行智能体")
    if assistant.status == "disabled":
        raise ApiError(409, "runtime.assistant_disabled", "智能体已停用")
    environment = db.scalar(
        select(TenantModelEnvironment).where(
            TenantModelEnvironment.tenant_id == membership.tenant_id,
            TenantModelEnvironment.environment == MODEL_ENVIRONMENT,
        )
    )
    if not environment_ready(environment):
        raise ApiError(409, "runtime.gateway_not_ready", "该环境尚未同步到 AI 网关，请先在设置中保存模型配置")
    # Model points are metered by T-011; until its counter exists this check is skipped.
    if get_usage_counter("monthly_points") is not None:
        if not check_quota(db, membership.tenant_id, "monthly_points", 0).allowed:
            raise ApiError(409, "plan.quota_exceeded", "本月模型点数已用完，请联系平台升级")


def _load_run(db: Session, membership: Membership, run_id: UUID, *, lock: bool = False) -> Run:
    """A run of this tenant whose assistant the caller may see; anything else is a 404."""
    statement = (
        select(Run)
        .join(Assistant, (Assistant.id == Run.assistant_id) & (Assistant.tenant_id == Run.tenant_id))
        .where(Run.id == run_id, Run.tenant_id == membership.tenant_id, Assistant.deleted_at.is_(None))
    )
    statement = _visible_statement(statement, membership, db)
    if lock:
        statement = statement.with_for_update(of=Run)
    run = db.scalar(statement)
    if run is None:
        raise ApiError(404, "not_found", "未找到指定运行")
    return run


def _require_console_run_owner(run: Run, membership: Membership) -> None:
    if run.source not in ("debug", "test") or run.created_by != membership.user_id:
        raise ApiError(404, "not_found", "未找到指定运行")


@router.post(
    "/assistants/{assistant_id}/runs",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_debug_run(
    assistant_id: UUID,
    payload: CreateRunRequest,
    membership: Membership = Depends(require_tenant_permission("assistants:test")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> CreateRunResponse:
    """Start a debug run of the assistant's current draft; follow it via ``GET /runs/{id}/events``."""
    assistant = _load(db, membership, assistant_id)
    _admit(db, membership, assistant)
    version = None
    if payload.version_id is not None:
        version = db.scalar(
            select(AssistantVersion).where(
                AssistantVersion.id == payload.version_id,
                AssistantVersion.assistant_id == assistant.id,
                AssistantVersion.tenant_id == assistant.tenant_id,
            )
        )
        if version is None:
            raise ApiError(404, "not_found", "未找到指定版本")
    elif payload.target == "live":
        version = live_version(db, assistant)
        if version is None:
            raise ApiError(409, "runtime.not_published", "智能体还没有已发布的版本")
    if version is not None:
        dsl = AssistantDSLv1.model_validate(version.snapshot["dsl"])  # the frozen snapshot, never the draft
        model_id = version.snapshot.get("model_id")
    else:
        try:
            dsl = dsl_from_draft(assistant, db)
        except RuntimeFailure as exc:
            raise ApiError(409, exc.code, exc.message) from exc
        model_id = assistant.draft_config.get("model_id")
    models, _ = _enabled_chat_models(db, membership.tenant_id)
    enabled = {str(model.id) for model, _ in models}
    if str(model_id) not in enabled and not (dsl.fallback_model_id and dsl.fallback_model_id in enabled):
        raise ApiError(409, "runtime.model_unavailable", "智能体所选模型未在当前环境启用")
    enforce_quota(db, membership.tenant_id, "monthly_points", 1, "本月模型点数已用完，请联系平台升级或等待下月重置")
    ensure_environment_active(db, membership.tenant_id, MODEL_ENVIRONMENT)
    if len(payload.message.strip()) > dsl.limits.max_input_chars:
        raise ApiError(422, "runtime.input_rejected", f"消息长度不能超过 {dsl.limits.max_input_chars} 个字符")

    if payload.conversation_id is not None:
        conversation = db.scalar(
            select(Conversation)
            .where(
                Conversation.id == payload.conversation_id,
                Conversation.tenant_id == membership.tenant_id,
                Conversation.assistant_id == assistant.id,
                Conversation.source.in_(("debug", "test")),
                Conversation.created_by == membership.user_id,
            )
            .with_for_update()
        )
        if conversation is None:
            raise ApiError(404, "not_found", "未找到指定会话")
        in_flight = db.scalar(
            select(Run.id).where(
                Run.conversation_id == conversation.id, Run.status.in_(("queued", "running", "awaiting"))
            ).limit(1)
        )
        if in_flight is not None:
            raise ApiError(409, "conversation.busy", "上一条消息仍在处理中，请稍后再发送")
    else:
        end_user = console_end_user(db, membership.tenant_id, db.get(User, membership.user_id))
        conversation = start_conversation(
            db, assistant=assistant, end_user=end_user, source="test" if version else "debug",
            environment=MODEL_ENVIRONMENT, created_by=membership.user_id,
        )
        if version:
            conversation.assistant_version = f"v{version.version}"

    run = Run(
        tenant_id=membership.tenant_id,
        assistant_id=assistant.id,
        conversation_id=conversation.id,
        version_id=version.id if version else None,
        draft_row_version=None if version else assistant.row_version,
        environment=MODEL_ENVIRONMENT,
        source="test" if version else "debug",
        status="queued",
        config=dsl.model_dump(mode="json"),
        input={"message": payload.message},
        created_by=membership.user_id,
    )
    db.add(run)
    db.flush()
    append_message(db, conversation, "user", payload.message, run_id=run.id)
    enqueue(
        db,
        "runtime.execute",
        {"run_id": str(run.id)},
        tenant_id=membership.tenant_id,
        idempotency_key=f"runtime.execute:{run.id}",
    )
    db.add(
        AuditEvent(
            tenant_id=membership.tenant_id,
            actor_user_id=membership.user_id,
            action="assistant.run_started",
            details={"assistant_id": str(assistant.id), "run_id": str(run.id), "source": "debug"},
        )
    )
    # Commits the run, its job and the audit row together with the first ``queued`` event.
    publish_run_event(db, run.id, "queued", {"assistant_id": str(assistant.id)}, tenant_id=membership.tenant_id)
    return CreateRunResponse(run_id=run.id, conversation_id=conversation.id)


@router.post("/runs/{run_id}/confirm", response_model=RunResponse)
def confirm_run(
    run_id: UUID,
    payload: ConfirmRunRequest,
    membership: Membership = Depends(require_tenant_permission("assistants:test")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> RunResponse:
    """Approve or reject the write a resumable run paused on (T-164). The open event stream continues after approval."""
    run = _load_run(db, membership, run_id, lock=True)
    _require_console_run_owner(run, membership)
    resolve_confirmation(
        db, run, approved=payload.approved, confirmation_seq=payload.confirmation_seq, actor_user_id=membership.user_id,
    )
    db.refresh(run)
    return RunResponse.model_validate(run, from_attributes=True)


@router.get("/runs/{run_id}", response_model=RunResponse)
def get_run(
    run_id: UUID,
    membership: Membership = Depends(require_tenant_permission("assistants:view")),
    db: Session = Depends(get_db),
) -> RunResponse:
    return RunResponse.model_validate(_load_run(db, membership, run_id), from_attributes=True)


@router.post("/runs/{run_id}/cancel", response_model=RunResponse)
def cancel_run(
    run_id: UUID,
    membership: Membership = Depends(require_tenant_permission("assistants:test")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> RunResponse:
    run = _load_run(db, membership, run_id, lock=True)
    if run.status in TERMINAL_STATUSES:
        raise ApiError(409, "run.not_cancellable", "运行已结束")
    if run.status == "awaiting":
        _require_console_run_owner(run, membership)
        resolve_confirmation(
            db, run, approved=False, confirmation_seq=int((run.pending_confirmation or {}).get("seq") or 0),
            actor_user_id=membership.user_id,
        )
        db.refresh(run)
        return RunResponse.model_validate(run, from_attributes=True)
    run.cancel_requested = True
    db.add(
        AuditEvent(
            tenant_id=membership.tenant_id,
            actor_user_id=membership.user_id,
            action="assistant.run_cancelled",
            details={"assistant_id": str(run.assistant_id), "run_id": str(run.id)},
        )
    )
    db.commit()
    # A queued run has no worker attached yet, so finish it here; a running one stops at its next chunk.
    if run.status == "queued":
        from zhideck.runtime.executor import execute_run

        execute_run(db, run.id)
        db.refresh(run)
    return RunResponse.model_validate(run, from_attributes=True)
