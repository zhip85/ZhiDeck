"""Chat execution for external callers: the open API (T-028) and the website widget (T-040).

Both reach the same path: resolve what runs (RUL-003: production runs the published version, development and
staging the latest draft), admit the request (PRD 5.5 steps 1–2), record the end user, conversation and run, queue
the run for the Worker and either wait for it or relay its events.
"""

import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck.conversations import append_message, start_conversation
from zhideck.entitlements import check_quota, environments_for, get_usage_counter, quota_limit
from zhideck.errors import ApiError
from zhideck.gateway_sync import environment_ready
from zhideck.models import Tenant, TenantModelEnvironment
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, EndUser, Message
from zhideck.models.runtime import Run
from zhideck.ratelimit import limiter
from zhideck.runtime.dsl import AssistantDSLv1, dsl_from_draft
from zhideck.runtime.errors import RuntimeFailure
from zhideck.runtime.executor import SERVING_TENANT_STATUSES
from zhideck.tenant_access import ENVIRONMENTS
from zhideck.usage import ensure_environment_active
from zhideck.worker.events import publish_run_event, stream_run_events
from zhideck.worker.queue import enqueue

TERMINAL = frozenset({"done", "error", "cancelled"})
WAIT_MARGIN_SECONDS = 30


@dataclass
class ChatTarget:
    assistant: Assistant
    dsl: AssistantDSLv1
    version_id: UUID | None
    label: str
    environment: str


# ---------------------------------------------------------------------------
# Admission.
# ---------------------------------------------------------------------------


def enforce_qps(db: Session, tenant: Tenant) -> None:
    """RUL-021: every API request counts against the tenant's QPS quota; over it, 429 with ``Retry-After``."""
    qps = quota_limit(db, tenant.id, "api_qps")
    if not qps:
        return
    decision = limiter.check(f"tenant:{tenant.id}", per_second=qps)
    if not decision.allowed:
        raise ApiError(429, "rate_limited", "请求过于频繁，已超过套餐的 QPS 限额", {"Retry-After": str(decision.retry_after)})


def enforce_visitor_limit(ip: str | None, scope: str, *, per_second: float = 1.0, burst: float = 20) -> None:
    """Anonymous widget traffic is also limited per address, so one visitor cannot spend a tenant's whole quota."""
    decision = limiter.check(f"visitor:{scope}:{ip or 'unknown'}", per_second=per_second, burst=burst)
    if not decision.allowed:
        raise ApiError(429, "rate_limited", "请求过于频繁，请稍后再试", {"Retry-After": str(decision.retry_after)})


def resolve_target(db: Session, tenant: Tenant, assistant_id: UUID, environment: str, message: str, *, frozen_version_id: UUID | None = None) -> ChatTarget:
    if environment not in ENVIRONMENTS or environment not in environments_for(db, tenant.id):
        raise ApiError(403, "environment_unavailable", "当前套餐不提供该环境")
    if tenant.status not in SERVING_TENANT_STATUSES:
        raise ApiError(403, "tenant_unavailable", "企业工作区当前不可用")
    assistant = db.scalar(
        select(Assistant).where(
            Assistant.id == assistant_id, Assistant.tenant_id == tenant.id, Assistant.deleted_at.is_(None)
        )
    )
    if assistant is None:  # another tenant's assistant looks exactly like a missing one
        raise ApiError(404, "assistant_not_found", "未找到指定智能体")
    if assistant.status == "builtin" and frozen_version_id is None:
        raise ApiError(404, "assistant_not_found", "未找到指定智能体")
    if assistant.status == "disabled":
        raise ApiError(409, "assistant_disabled", "智能体已停用")
    config = db.scalar(
        select(TenantModelEnvironment).where(
            TenantModelEnvironment.tenant_id == tenant.id, TenantModelEnvironment.environment == environment
        )
    )
    if not environment_ready(config):
        raise ApiError(503, "service_unavailable", "模型服务暂不可用，请稍后重试")
    from zhideck.assistant_versions import (
        live_version,  # lazy: the schemas package imports the API package
    )

    if environment == "production":
        if frozen_version_id is not None:
            from zhideck.models.assistants import AssistantVersion
            version = db.scalar(select(AssistantVersion).where(AssistantVersion.id == frozen_version_id,
                AssistantVersion.assistant_id == assistant.id, AssistantVersion.tenant_id == tenant.id))
        else:
            version = live_version(db, assistant)
        if version is None:
            raise ApiError(409, "assistant_not_published", "智能体还没有已发布的版本")
        dsl = AssistantDSLv1.model_validate(version.snapshot["dsl"])  # the frozen snapshot, never the draft
        model_id, version_id, label = version.snapshot.get("model_id"), version.id, f"v{version.version}"
    else:
        try:
            dsl = dsl_from_draft(assistant, db)
        except RuntimeFailure as exc:
            raise ApiError(409, "assistant_not_ready", exc.message) from exc
        model_id, version_id, label = assistant.draft_config.get("model_id"), None, f"draft:{assistant.draft_version}"
    from zhideck.api.assistants import _enabled_chat_models

    models, _ = _enabled_chat_models(db, tenant.id, environment)
    enabled = {str(model.id) for model, _ in models}
    if str(model_id) not in enabled and not (dsl.fallback_model_id and dsl.fallback_model_id in enabled):
        raise ApiError(503, "service_unavailable", "智能体所选模型当前不可用")  # the backup model keeps an agent running (T-061)
    if len(message.strip()) > dsl.limits.max_input_chars:
        raise ApiError(422, "invalid_request", f"message：长度不能超过 {dsl.limits.max_input_chars} 个字符")
    if get_usage_counter("monthly_points") is not None and not check_quota(db, tenant.id, "monthly_points", 1).allowed:
        raise ApiError(402, "quota_exceeded", "本月模型点数已用完")
    ensure_environment_active(db, tenant.id, environment)
    return ChatTarget(assistant, dsl, version_id, label, environment)


# ---------------------------------------------------------------------------
# Starting a run.
# ---------------------------------------------------------------------------


def _end_user(db: Session, tenant_id: UUID, channel_type: str, external_id: str, name: str | None) -> EndUser:
    statement = select(EndUser).where(
        EndUser.tenant_id == tenant_id, EndUser.channel_type == channel_type, EndUser.external_id == external_id
    )
    end_user = db.scalar(statement)
    if end_user is None:
        end_user = EndUser(tenant_id=tenant_id, channel_type=channel_type, external_id=external_id, name=name)
        try:
            with db.begin_nested():
                db.add(end_user)
                db.flush()
        except Exception:  # noqa: BLE001 - a concurrent request created the same identity first
            end_user = db.scalar(statement)
            if end_user is None:
                raise
    elif name and end_user.name != name:
        end_user.name = name
    return end_user


def end_user_for(db: Session, tenant_id: UUID, channel_type: str, external_id: str, name: str | None) -> EndUser:
    return _end_user(db, tenant_id, channel_type, external_id, name)


def start_chat(
    db: Session,
    target: ChatTarget,
    *,
    source: str,
    channel_type: str,
    channel_instance_id: UUID | None,
    external_id: str,
    end_user_name: str | None,
    message: str,
    conversation_id: UUID | None,
    message_context: str | None = None,
    on_user_message: Callable[[Message], None] | None = None,
    on_create: Callable[[Conversation], None] | None = None,
) -> tuple[Run, Conversation]:
    assistant = target.assistant
    organization_id = db.scalar(
        select(Assistant.organization_id).where(
            Assistant.id == assistant.id, Assistant.tenant_id == assistant.tenant_id,
        ).with_for_update(read=True)
    )
    if organization_id is None:
        raise ApiError(404, "not_found", "未找到指定智能体")
    end_user = _end_user(db, assistant.tenant_id, channel_type, external_id, end_user_name)
    if conversation_id is not None:
        conversation = db.scalar(
            select(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == assistant.tenant_id,
                Conversation.assistant_id == assistant.id,
                Conversation.end_user_id == end_user.id,
                Conversation.source == source,
                Conversation.environment == target.environment,  # a development key never touches production conversations
            )
            .with_for_update()
        )
        if conversation is None:
            raise ApiError(404, "conversation_not_found", "未找到指定会话")
        if conversation.channel_instance_id != channel_instance_id:
            # A conversation keeps the channel snapshot it started with. Apart from preventing components and experience
            # settings from changing mid-conversation, treating a mismatched channel as missing avoids exposing its identity.
            raise ApiError(404, "conversation_not_found", "未找到指定会话")
        in_flight = db.scalar(
            select(Run.id).where(Run.conversation_id == conversation.id, Run.status.in_(("queued", "running", "awaiting"))).limit(1)
        )
        if in_flight is not None:
            raise ApiError(409, "conversation_busy", "上一条消息仍在处理中，请稍后再发送")
    else:
        conversation = start_conversation(
            db, assistant=assistant, end_user=end_user, source=source, environment=target.environment, created_by=None
        )
        conversation.assistant_version = target.label
        conversation.channel_instance_id = channel_instance_id
        if on_create is not None:
            on_create(conversation)  # set before the run commits, so a new conversation is never seen half-made
    run = Run(
        tenant_id=assistant.tenant_id,
        assistant_id=assistant.id,
        dashboard_organization_id=organization_id,
        conversation_id=conversation.id,
        version_id=target.version_id,
        draft_row_version=None if target.version_id else assistant.row_version,
        environment=target.environment,
        source=source,
        status="queued",
        config=target.dsl.model_dump(mode="json"),
        input={"message": f"{message}\n\n{message_context}" if message_context else message},
        created_by=None,
    )
    db.add(run)
    db.flush()
    user_message = append_message(db, conversation, "user", message, run_id=run.id)
    if on_user_message is not None:
        on_user_message(user_message)
    enqueue(
        db, "runtime.execute", {"run_id": str(run.id)}, tenant_id=assistant.tenant_id,
        idempotency_key=f"runtime.execute:{run.id}",
    )
    # Commits the run, its job and the first ``queued`` event together.
    publish_run_event(db, run.id, "queued", {"assistant_id": str(assistant.id)}, tenant_id=assistant.tenant_id)
    return run, conversation


# ---------------------------------------------------------------------------
# Waiting for / relaying the result.
# ---------------------------------------------------------------------------


def _label_of(db: Session, run_id: UUID) -> dict[str, str] | None:
    """T-131: the explicit AI-generated label of the run's tenant, or ``None`` where its region does not require one."""
    from zhideck import (
        ai_label,  # imported here: this module sits in an import cycle with the runtime
    )

    run = db.get(Run, run_id)
    label = ai_label.label_for_tenant(db, run.tenant_id) if run is not None else None
    return label.public() if label else None


def _usage(data: dict) -> dict[str, int | None]:
    usage = data.get("usage") or {}
    return {"input_tokens": usage.get("input"), "output_tokens": usage.get("output")}


def wait_for_reply(bind, run_id: UUID, *, timeout_seconds: int, show_sources: bool | None = None) -> dict:
    """Block until the run ends and return the public reply; used by non-streaming requests."""
    deadline = time.monotonic() + timeout_seconds + WAIT_MARGIN_SECONDS
    text = ""
    with Session(bind=bind) as db:
        for event in stream_run_events(db, run_id, 0, heartbeat=True):
            if event is not None:
                if event["type"] == "token":
                    text += event["data"].get("text", "")
                elif event["type"] == "done":
                    reply = {"content": event["data"].get("text", text), "usage": _usage(event["data"]), "widgets": event["data"].get("widgets") or [], "message_id": event["data"].get("message_id"), "ai_generated": True, "ai_label": _label_of(db, run_id)}
                    if show_sources is True:
                        reply["citations"] = _citations(event["data"])
                    elif show_sources is None:
                        reply["citations"] = _portal_citations(event["data"])
                    return reply
                elif event["type"] == "error":
                    raise ApiError(502, "run_failed", event["data"].get("message", "智能体运行失败"))
                elif event["type"] == "cancelled":
                    raise ApiError(409, "run_cancelled", "运行已取消")
                elif event["type"] == "confirmation_required":
                    raise ApiError(409, "confirmation_required", "该操作需要用户确认后才能执行")
            if time.monotonic() > deadline:
                raise ApiError(504, "timeout", "智能体响应超时")
    raise ApiError(504, "timeout", "智能体响应超时")


def _citations(done: dict) -> list[dict]:
    """A deliberately small public projection: no IDs, snippets, paths, scores or raw FAQ questions."""
    public: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for citation in (done.get("retrieval") or {}).get("citations", []):
        source_type = "faq" if citation.get("kind") == "faq" else "document"
        raw_title = str(citation.get("document_name") or "知识库文档").replace("\\", "/")
        title = "来自标准问答" if source_type == "faq" else raw_title.rsplit("/", 1)[-1]
        item = {
            "knowledge_base": str(citation.get("kb_name") or "知识库"),
            "source_type": source_type,
            "document_title": title,
        }
        key = (item["knowledge_base"], item["source_type"], item["document_title"])
        if key not in seen:
            public.append(item)
            seen.add(key)
    return public


def _portal_citations(done: dict) -> list[dict]:
    """The existing employee-portal shape; internal users keep snippets and are not governed by the channel switch."""
    return [
        {"document": c.get("document_name"), "snippet": c.get("snippet"), "kind": c.get("kind", "document")}
        for c in (done.get("retrieval") or {}).get("citations", [])
    ]


def relay_events(
    bind, run_id: UUID, conversation_id: UUID, *, timeout_seconds: int, show_sources: bool | None = None,
    after_seq: int = 0,
) -> Iterator[str]:
    """Server-sent events for ``stream=true``: ``start``, ``delta``…, then ``done`` or ``error``.

    Internal pipeline ``step`` events are not exposed to external callers.
    """

    def frame(name: str, payload: dict) -> str:
        return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    yield frame("start", {"conversation_id": str(conversation_id), "run_id": str(run_id)})
    deadline = time.monotonic() + timeout_seconds + WAIT_MARGIN_SECONDS
    with Session(bind=bind) as db:
        for event in stream_run_events(db, run_id, after_seq, heartbeat=True):
            if event is None:
                yield ": keepalive\n\n"
            elif event["type"] == "token":
                yield frame("delta", {"text": event["data"].get("text", "")})
            elif event["type"] == "confirmation_required":
                yield frame("confirmation_required", {**event["data"], "seq": event["seq"]})
                return
            elif event["type"] == "confirmation_accepted":
                yield frame("confirmation_accepted", {**event["data"], "seq": event["seq"]})
            elif event["type"] == "done":
                payload = {"message": {"role": "assistant", "content": event["data"].get("text", "")}, "usage": _usage(event["data"]), "widgets": event["data"].get("widgets") or [], "message_id": event["data"].get("message_id"), "ai_generated": True, "ai_label": _label_of(db, run_id)}
                if show_sources is True:
                    payload["citations"] = _citations(event["data"])
                elif show_sources is None:
                    payload["citations"] = _portal_citations(event["data"])
                yield frame("done", payload)
                return
            elif event["type"] in ("error", "cancelled"):
                yield frame("error", {"code": event["data"].get("code", event["type"]), "message": event["data"].get("message", "智能体运行失败")})
                return
            if time.monotonic() > deadline:
                yield frame("error", {"code": "timeout", "message": "智能体响应超时"})
                return
