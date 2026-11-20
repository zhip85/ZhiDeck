"""Live conversations (T-080, OPS-001–005): every conversation the caller may see, a preview of the latest turn, the full detail, the visitor's memory."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from beework.api.assistants import _can_edit, _visible_statement
from beework.api.conventions import ApiError, Page, Pagination, get_pagination  # noqa: F401
from beework.auth import require_csrf
from beework.db import get_db
from beework.models import AuditEvent, Membership
from beework.models.assistants import Assistant
from beework.models.conversations import Conversation, EndUser, Message
from beework.models.jobs import RunEvent
from beework.models.memory import EndUserMemory
from beework.models.runtime import Run
from beework.pii import redact_text
from beework.rbac import membership_can, require_tenant_permission
from beework.schemas.live_conversations import (
    ConversationPreview,
    DetailMessage,
    DetailMeta,
    DetailUser,
    LiveConversation,
    LiveConversationDetail,
    LiveConversationPage,
    MemoryItem,
    MemoryList,
    PreviewStep,
    QualityDetail,
    StatusCounts,
)

router = APIRouter()
RANGES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
# A viewer reads conversations with personal data masked even where the tenant stores them in clear (the compliance setting masks what is stored).
MASKED_ROLES = frozenset({"viewer"})


def _see(membership: Membership, text: str | None) -> str | None:
    if text is None or membership.role not in MASKED_ROLES:
        return text
    return redact_text(text)


def _base(db: Session, membership: Membership, environment: str):
    statement = (
        select(Conversation, Assistant)
        .join(Assistant, (Assistant.id == Conversation.assistant_id) & (Assistant.tenant_id == Conversation.tenant_id))
        .where(
            Conversation.tenant_id == membership.tenant_id, Assistant.deleted_at.is_(None),
            Conversation.source != "portal",  # employees' portal conversations are private to them (T-143)
            Conversation.environment == environment,
        )
    )
    return _visible_statement(statement, membership, db)


def _label(conversation: Conversation, user: EndUser | None, membership: Membership) -> str:
    name = conversation.end_user_name or (user.name if user else None)
    identity = user.external_id if user else None
    return _see(membership, name or identity or str(conversation.id)[:8]) or ""


def _users(db: Session, conversations: list[Conversation]) -> dict[UUID, EndUser]:
    ids = {c.end_user_id for c in conversations if c.end_user_id}
    return {u.id: u for u in db.scalars(select(EndUser).where(EndUser.id.in_(ids)))} if ids else {}


@router.get("/live-conversations", response_model=LiveConversationPage)
def list_live(
    q: str | None = Query(default=None, max_length=120, description="User name / identity, or a conversation id"),
    assistant_ids: list[UUID] = Query(default_factory=list),
    range: str = Query(default="24h", pattern="^(1h|24h|7d|30d|custom)$"),  # noqa: A002
    since: datetime | None = None,
    until: datetime | None = None,
    channel: str | None = Query(default=None, max_length=24),
    status_: str | None = Query(default=None, alias="status", pattern="^(in_progress|handoff|resolved|abandoned)$"),
    environment: str = Query(default="production", pattern="^(development|staging|production)$"),
    pagination: Pagination = Depends(get_pagination),
    membership: Membership = Depends(require_tenant_permission("conversations:view")),
    db: Session = Depends(get_db),
) -> LiveConversationPage:
    statement = _base(db, membership, environment)
    now = datetime.now(UTC)
    if range == "custom":
        if since:
            statement = statement.where(Conversation.last_active_at >= since)
        if until:
            statement = statement.where(Conversation.last_active_at <= until)
    else:
        statement = statement.where(Conversation.last_active_at >= now - RANGES[range])
    if assistant_ids:
        statement = statement.where(Conversation.assistant_id.in_(assistant_ids))
    if channel:
        statement = statement.where(Conversation.source == channel)
    if q and q.strip():
        needle = q.strip()
        try:
            statement = statement.where(Conversation.id == UUID(needle))
        except ValueError:
            like = f"%{needle.lower()}%"
            by_user = select(EndUser.id).where(EndUser.tenant_id == membership.tenant_id, or_(func.lower(EndUser.name).like(like), func.lower(EndUser.external_id).like(like)))
            statement = statement.where(or_(func.lower(Conversation.end_user_name).like(like), Conversation.end_user_id.in_(by_user)))
    counted = dict(db.execute(statement.with_only_columns(Conversation.status, func.count()).group_by(Conversation.status).order_by(None)).all())
    if status_:
        statement = statement.where(Conversation.status == status_)
    total = db.scalar(select(func.count()).select_from(statement.with_only_columns(Conversation.id).subquery())) or 0
    rows = db.execute(statement.order_by(Conversation.last_active_at.desc(), Conversation.id).offset(pagination.offset).limit(pagination.limit)).all()
    conversations = [c for c, _ in rows]
    users = _users(db, conversations)
    latency = dict(db.execute(
        select(Run.conversation_id, func.avg(Run.latency_ms)).where(Run.conversation_id.in_([c.id for c in conversations]), Run.latency_ms.is_not(None)).group_by(Run.conversation_id)
    ).all()) if conversations else {}
    items = [
        LiveConversation(
            id=c.id, assistant_id=c.assistant_id, assistant_name=a.name, user_label=_label(c, users.get(c.end_user_id), membership),
            channel=users[c.end_user_id].channel_type if c.end_user_id in users else c.source, intent=c.intent, quality_score=c.quality_score,
            latency_ms=int(latency[c.id]) if latency.get(c.id) is not None else None, status=c.status, turns=c.turns, started_at=c.started_at, last_active_at=c.last_active_at,
        )
        for c, a in rows
    ]
    return LiveConversationPage(items=items, total=total, limit=pagination.limit, offset=pagination.offset, counts=StatusCounts(**{k: v for k, v in counted.items() if k in StatusCounts.model_fields}))


def _load(db: Session, membership: Membership, conversation_id: UUID) -> tuple[Conversation, Assistant]:
    row = db.execute(_base_any_env(db, membership).where(Conversation.id == conversation_id)).first()
    if row is None:
        raise ApiError(404, "not_found", "未找到指定会话")
    return row[0], row[1]


def _base_any_env(db: Session, membership: Membership):
    statement = (
        select(Conversation, Assistant)
        .join(Assistant, (Assistant.id == Conversation.assistant_id) & (Assistant.tenant_id == Conversation.tenant_id))
        .where(Conversation.tenant_id == membership.tenant_id, Assistant.deleted_at.is_(None), Conversation.source != "portal")
    )
    return _visible_statement(statement, membership, db)


def _step_detail(name: str, data: dict) -> str | None:
    route = data.get("route") or {}
    if name == "route" and route:
        target = (route.get("target") or {}).get("name")
        return f"路径 {route.get('path')}" + (f" · {target}" if target else "") + (f" · 转 B：{route['handoff']}" if route.get("handoff") else "")
    if name == "execute" and data.get("retrieval_mode") not in (None, "none"):
        return f"检索：{data['retrieval_mode']}"
    if name in ("pii_input", "pii_output"):
        hits = data.get("hits") or []
        return f"命中 {len(hits)} 条规则" if hits else "已通过"
    if name == "components" and (data.get("components") or {}).get("blocks"):
        return f"{len(data['components']['blocks'])} 个组件"
    return None


@router.get("/live-conversations/{conversation_id}/preview", response_model=ConversationPreview)
def preview(conversation_id: UUID, membership: Membership = Depends(require_tenant_permission("conversations:view")), db: Session = Depends(get_db)) -> ConversationPreview:
    """OPS-003: the latest question and what each stage of the latest turn did, with how long it took."""
    conversation, _assistant = _load(db, membership, conversation_id)
    user = db.get(EndUser, conversation.end_user_id) if conversation.end_user_id else None
    question = db.scalar(select(Message.content).where(Message.conversation_id == conversation.id, Message.role == "user").order_by(Message.seq.desc()).limit(1))
    run = db.scalar(select(Run).where(Run.conversation_id == conversation.id).order_by(Run.created_at.desc()).limit(1))
    steps: list[PreviewStep] = []
    if run is not None:
        latest: dict[str, RunEvent] = {}
        for event in db.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "step").order_by(RunEvent.seq)):
            latest[str(event.data.get("name"))] = event  # a stage's last event says how it ended
        for name, event in latest.items():
            steps.append(PreviewStep(name=name, status=str(event.data.get("status")), duration_ms=event.data.get("duration_ms"), detail=_step_detail(name, event.data)))
    return ConversationPreview(
        id=conversation.id, status=conversation.status, started_at=conversation.started_at, user_label=_label(conversation, user, membership),
        channel=user.channel_type if user else conversation.source, country=conversation.country, last_question=_see(membership, question),
        run_id=run.id if run else None, trace_available=bool(run and run.trace_url), steps=steps,
    )


def _mask_identity(value: str) -> str:
    return value if len(value) <= 4 else value[:2] + "•" * (len(value) - 4) + value[-2:]


@router.get("/live-conversations/{conversation_id}", response_model=LiveConversationDetail)
def detail(conversation_id: UUID, membership: Membership = Depends(require_tenant_permission("conversations:view")), db: Session = Depends(get_db)) -> LiveConversationDetail:
    conversation, assistant = _load(db, membership, conversation_id)
    user = db.get(EndUser, conversation.end_user_id) if conversation.end_user_id else None
    rows = list(db.scalars(select(Message).where(Message.conversation_id == conversation.id).order_by(Message.seq)))
    masked = membership.role in MASKED_ROLES
    return LiveConversationDetail(
        id=conversation.id, assistant_id=assistant.id, assistant_name=assistant.name, status=conversation.status,
        channel=user.channel_type if user else conversation.source,
        user=DetailUser(
            id=user.id if user else None, name=_see(membership, conversation.end_user_name or (user.name if user else None)), channel_type=user.channel_type if user else None,
            identity=(_mask_identity(user.external_id) if masked else user.external_id) if user else None, country=conversation.country, vip=bool(user and user.vip),
        ),
        meta=DetailMeta(
            assistant_version=conversation.assistant_version, environment=conversation.environment, started_at=conversation.started_at, ended_at=conversation.ended_at,
            turns=conversation.turns, tokens=conversation.tokens, csat=float(conversation.csat) if conversation.csat is not None else None,
            quality_score=conversation.quality_score, quality_detail=QualityDetail(**conversation.quality_detail) if conversation.quality_detail else None, intent=conversation.intent,
        ),
        messages=[DetailMessage(id=m.id, seq=m.seq, role=m.role, content=_see(membership, m.content) or "", feedback=m.feedback, run_id=m.run_id, trace_id=m.trace_id, citations=m.citations, created_at=m.created_at) for m in rows],
        can_intervene=membership_can(db, membership, "conversations:intervene"), can_export=membership_can(db, membership, "conversations:export"),
        can_delete_memory=membership_can(db, membership, "conversations:intervene"),
        can_annotate=membership_can(db, membership, "annotations:edit"),
        can_delete_annotation=membership_can(db, membership, "annotations:delete"),
        can_create_faq=membership_can(db, membership, "annotations:edit") and membership_can(db, membership, "faq:edit"),
        can_create_test_case=membership_can(db, membership, "annotations:edit") and _can_edit(membership, assistant, db) and membership_can(db, membership, "assistants:edit") and membership_can(db, membership, "evaluations:edit"),
    )


@router.get("/live-conversations/{conversation_id}/memory", response_model=MemoryList)
def memory(conversation_id: UUID, membership: Membership = Depends(require_tenant_permission("conversations:view")), db: Session = Depends(get_db)) -> MemoryList:
    """What the assistant remembers of this visitor (OPS-004): this assistant's own memories and the profile shared by all assistants."""
    conversation, assistant = _load(db, membership, conversation_id)
    if conversation.end_user_id is None:
        return MemoryList(items=[])
    rows = db.scalars(
        select(EndUserMemory).where(
            EndUserMemory.tenant_id == membership.tenant_id, EndUserMemory.end_user_id == conversation.end_user_id,
            or_(EndUserMemory.assistant_id == assistant.id, EndUserMemory.assistant_id.is_(None)),
        ).order_by(EndUserMemory.created_at.desc())
    )
    return MemoryList(items=[MemoryItem(id=m.id, file=m.file, type=m.type, content=_see(membership, m.content) or "", assistant_id=m.assistant_id, created_at=m.created_at) for m in rows])


@router.delete("/live-conversations/{conversation_id}/memory/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    conversation_id: UUID,
    memory_id: UUID,
    membership: Membership = Depends(require_tenant_permission("conversations:intervene")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> Response:
    conversation, assistant = _load(db, membership, conversation_id)
    entry = db.scalar(select(EndUserMemory).where(
        EndUserMemory.id == memory_id, EndUserMemory.tenant_id == membership.tenant_id, EndUserMemory.end_user_id == conversation.end_user_id,
        or_(EndUserMemory.assistant_id == assistant.id, EndUserMemory.assistant_id.is_(None)),
    ))
    if entry is None:
        raise ApiError(404, "not_found", "未找到指定记忆")
    db.execute(delete(EndUserMemory).where(EndUserMemory.id == entry.id))
    db.add(AuditEvent(tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action="memory.entry_deleted", details={"conversation_id": str(conversation.id), "file": entry.file}))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

