"""AI portal — the employee's own conversations and projects (T-143, 演进 PRD 11.2–11.3).

Everything here is the employee's own: another employee's conversation or project is indistinguishable from a missing one
(404) and administrators have no view of them. Every endpoint needs a portal seat (T-151); features the administrator
switched off (projects, pinning, search) answer 403 ``portal.feature_disabled`` (T-141). Messages run through the ordinary
runtime — frozen live version, OC pipeline, tracing, usage — with ``source=portal``.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import false, func, select
from sqlalchemy.orm import Session

from zhideck import portal_attachments, portal_service
from zhideck.api.devauto import visible_mount
from zhideck.auth import get_current_user, require_csrf
from zhideck.channel_chat import (
    relay_events,
    resolve_target,
    start_chat,
    wait_for_reply,
)
from zhideck.db import get_db
from zhideck.errors import ApiError
from zhideck.models import AuditEvent, Membership, Tenant, User
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, EndUser, Message
from zhideck.models.jobs import RunEvent
from zhideck.models.portal import PortalApp
from zhideck.models.portal_attachments import PortalAttachment
from zhideck.models.portal_chat import PortalProject
from zhideck.models.runtime import Run
from zhideck.run_confirmation import confirm_run as resolve_confirmation
from zhideck.schemas.portal_attachments import PortalAttachmentEntry
from zhideck.schemas.portal_chat import (
    AppLibrary,
    ChatConfirmation,
    ChatConfirmationResponse,
    ChatReply,
    ChatRequest,
    CitationEntry,
    ConversationEntry,
    ConversationList,
    ConversationPatch,
    FeedbackBody,
    MessageEntry,
    MessageList,
    PendingChatConfirmation,
    PortalAppEntry,
    PortalResourceEntry,
    PortalResourceList,
    ProjectBody,
    ProjectDetail,
    ProjectEntry,
)

router = APIRouter()
seat = Depends(portal_service.require_portal_seat)
TITLE_MAX = 30
NOT_FOUND = ("not_found", "未找到指定内容")


def _feature(db: Session, membership: Membership, feature: str) -> None:
    if not portal_service.feature_enabled(db, membership.tenant_id, feature):
        raise ApiError(403, "portal.feature_disabled", "管理员已关闭此功能")


def _audit(db: Session, membership: Membership, action: str, details: dict[str, str]) -> None:
    db.add(AuditEvent(tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action=action, details=details))


def _end_user(db: Session, membership: Membership) -> EndUser | None:
    return db.scalar(
        select(EndUser).where(
            EndUser.tenant_id == membership.tenant_id, EndUser.channel_type == "portal", EndUser.external_id == str(membership.user_id)
        )
    )


def _own_conversations(db: Session, membership: Membership):
    end_user = _end_user(db, membership)
    owner = Conversation.end_user_id == end_user.id if end_user is not None else false()
    return select(Conversation).where(
        Conversation.tenant_id == membership.tenant_id, Conversation.source == "portal",
        owner, Conversation.deleted_at.is_(None),
    )


def _conversation(db: Session, membership: Membership, conversation_id: UUID) -> Conversation:
    conversation = db.scalar(_own_conversations(db, membership).where(Conversation.id == conversation_id))
    if conversation is None:
        raise ApiError(404, *NOT_FOUND)
    return conversation


def _app_available(db: Session, app: PortalApp | None) -> bool:
    return app is not None and app.deleted_at is None and app.status == "listed" and portal_service.resolve_source(db, app)[0] == "available"


def _entry(db: Session, membership: Membership, conversation: Conversation, apps: dict[UUID, PortalApp | None]) -> ConversationEntry:
    app = apps.get(conversation.portal_app_id) if conversation.portal_app_id else None
    reason = None
    snapshot = conversation.portal_agent_snapshot
    if conversation.portal_app_id is not None:
        if not _app_available(db, app):
            reason = "app_unavailable"
    elif snapshot is None:
        reason = "legacy_origin_unknown"
    elif snapshot.get("kind") == "legacy_assistant" and not snapshot.get("assistant_version_id"):
        reason = "legacy_version_unknown"
    return ConversationEntry(
        id=conversation.id, title=conversation.title or "新对话", app_id=conversation.portal_app_id,
        app_name=app.name if app is not None else None, project_id=conversation.project_id,
        pinned=conversation.pinned_at is not None, last_active_at=conversation.last_active_at,
        readonly=reason is not None, readonly_reason=reason,
    )


def _apps_by_id(db: Session, conversations: list[Conversation]) -> dict[UUID, PortalApp | None]:
    ids = {c.portal_app_id for c in conversations if c.portal_app_id}
    return {app.id: app for app in db.scalars(select(PortalApp).where(PortalApp.id.in_(ids)))} if ids else {}


def _hidden(db: Session, membership: Membership, entry: ConversationEntry) -> bool:
    """A conversation of a delisted app is shown read-only or not at all, as the administrator set (T-141)."""
    return entry.app_id is not None and entry.readonly and portal_service.load_settings(db, membership.tenant_id)[0].delisted_history == "hidden"


def _project(db: Session, membership: Membership, project_id: UUID) -> PortalProject:
    project = db.get(PortalProject, project_id)
    if project is None or project.deleted_at is not None or project.tenant_id != membership.tenant_id or project.user_id != membership.user_id:
        raise ApiError(404, *NOT_FOUND)
    return project


# ---------------------------------------------------------------------------
# Apps (the picker; the full library with search and categories is T-144).
# ---------------------------------------------------------------------------


@router.get("/portal/me/apps", response_model=list[PortalAppEntry])
def my_apps(membership: Membership = seat, db: Session = Depends(get_db)) -> list[PortalAppEntry]:
    return [_app_entry(db, a) for a in portal_service.visible_apps(db, membership)]


@router.get("/portal/me/agent-resources", response_model=PortalResourceList)
def my_agent_resources(membership: Membership = seat, db: Session = Depends(get_db)) -> PortalResourceList:
    """KB / skill / chatflow / tool entries bound to the enterprise agent and allowed for this employee."""
    from zhideck.portal_resource_runtime import visible_to_member

    return PortalResourceList(items=[
        PortalResourceEntry(
            id=entry.id, name=entry.name, description=entry.description or entry.intent_description,
            kind=entry.kind, app_id=UUID(str(binding["app_id"])) if binding.get("app_id") else None,
        )
        for entry, binding in visible_to_member(db, membership)
    ])


def suggested_questions_of(db: Session, assistant_id: UUID | None) -> list[str]:
    """The questions an empty conversation offers: the published agent's own list (frozen in its live version), none when it switched them off."""
    from zhideck.assistant_versions import live_version

    assistant = db.get(Assistant, assistant_id) if assistant_id is not None else None
    live = live_version(db, assistant) if assistant is not None and assistant.deleted_at is None else None
    config = ((live.snapshot or {}).get("config") or {}) if live is not None else {}
    if config.get("suggested_questions", True) is False:
        return []
    return [str(item) for item in (config.get("suggested_items") or [])][:4]


def _app_entry(db: Session, app: PortalApp) -> PortalAppEntry:
    return PortalAppEntry(
        id=app.id, name=app.name, description=app.description, category=app.category, icon=app.icon, featured=app.featured, mode=app.mode,
        suggested_questions=suggested_questions_of(db, app.source_id) if app.source_type == "agent" else [],
    )


def _library_access(membership: Membership = seat, db: Session = Depends(get_db)) -> Membership:
    _feature(db, membership, "app_library")  # the seat is checked first, by the dependency above
    return membership


@router.get("/portal/me/app-library", response_model=AppLibrary)
def app_library(
    q: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=24),
    membership: Membership = Depends(_library_access),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppLibrary:
    """The library page (演进 PRD 11.4): only what this employee may use; search by name / description / category, filter by
    category, recommended apps first. Off when the administrator switched the app library off (T-141)."""
    visible = portal_service.visible_apps(db, membership)
    mount = visible_mount(db, membership, user)
    devauto_entry = PortalAppEntry(
        id=mount.id, name="DevAuto", description="查看双线派单队列、任务、确认和巡查",
        category="DevAuto", icon="", featured=False, mode="devauto",
    ) if mount else None
    needle = (q or "").strip().lower()
    shown = [
        app for app in visible
        if (not category or app.category == category)
        and (not needle or needle in f"{app.name}\n{app.description}\n{app.category}".lower())
    ]
    items = [_app_entry(db, app) for app in shown]
    categories = {app.category for app in visible if app.category}
    if devauto_entry:
        categories.add(devauto_entry.category)
        search_text = f"devauto {devauto_entry.description} dispatch queues tasks confirmations patrol"
        if (not category or category == devauto_entry.category) and needle in search_text:
            items.append(devauto_entry)
    return AppLibrary(items=items, categories=sorted(categories), total=len(items))


@router.get("/portal/me/apps/{app_id}", response_model=PortalAppEntry)
def my_app(app_id: UUID, membership: Membership = seat, db: Session = Depends(get_db)) -> PortalAppEntry:
    app = next((a for a in portal_service.visible_apps(db, membership) if a.id == app_id), None)
    if app is None:  # unlisted, out of scope and non-existent look the same
        raise ApiError(404, *NOT_FOUND)
    return _app_entry(db, app)


# ---------------------------------------------------------------------------
# Conversations.
# ---------------------------------------------------------------------------


@router.get("/portal/me/conversations", response_model=ConversationList)
def list_conversations(
    q: str | None = Query(default=None, max_length=100),
    project_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    membership: Membership = seat,
    db: Session = Depends(get_db),
) -> ConversationList:
    """Pinned first, then most recently used."""
    statement = _own_conversations(db, membership)
    if q and q.strip():
        _feature(db, membership, "search")
        statement = statement.where(func.lower(func.coalesce(Conversation.title, "")).like(f"%{q.strip().lower()}%"))
    if project_id is not None:
        _feature(db, membership, "projects")
        _project(db, membership, project_id)
        statement = statement.where(Conversation.project_id == project_id)
    rows = list(db.scalars(statement.order_by(Conversation.pinned_at.is_(None), Conversation.pinned_at.desc(), Conversation.last_active_at.desc(), Conversation.id)))
    apps = _apps_by_id(db, rows)
    entries = [e for e in (_entry(db, membership, c, apps) for c in rows) if not _hidden(db, membership, e)]
    return ConversationList(items=entries[offset:offset + limit], total=len(entries), limit=limit, offset=offset)


@router.get("/portal/me/conversations/{conversation_id}/messages", response_model=MessageList)
def conversation_messages(conversation_id: UUID, membership: Membership = seat, db: Session = Depends(get_db)) -> MessageList:
    conversation = _conversation(db, membership, conversation_id)
    entry = _entry(db, membership, conversation, _apps_by_id(db, [conversation]))
    if _hidden(db, membership, entry):
        raise ApiError(404, *NOT_FOUND)
    active_run = db.scalar(
        select(Run).where(
            Run.conversation_id == conversation.id, Run.tenant_id == membership.tenant_id,
            Run.source == "portal", Run.status.in_(("awaiting", "queued", "running")),
        ).order_by(Run.created_at.desc()).limit(1)
    )
    rows = list(db.scalars(
        select(Message).where(Message.conversation_id == conversation.id, Message.role.in_(("user", "assistant"))).order_by(Message.seq)
    ))
    attachments_by_message: dict[UUID, list[PortalAttachmentEntry]] = {}
    if rows:
        attachments = db.scalars(select(PortalAttachment).where(
            PortalAttachment.tenant_id == membership.tenant_id,
            PortalAttachment.message_id.in_([message.id for message in rows]),
        ).order_by(PortalAttachment.created_at, PortalAttachment.id))
        for attachment in attachments:
            attachments_by_message.setdefault(attachment.message_id, []).append(PortalAttachmentEntry(
                id=attachment.id, filename=attachment.filename, format=attachment.format, size_bytes=attachment.size_bytes,
            ))
    pending_confirmation = None
    if active_run and (active_run.pending_confirmation or {}).get("status") in ("pending", "confirmed"):
        confirmation_status = active_run.pending_confirmation["status"]
        event_type = "confirmation_required" if confirmation_status == "pending" else "confirmation_accepted"
        confirmation_event = db.scalar(
            select(RunEvent).where(
                RunEvent.run_id == active_run.id, RunEvent.tenant_id == membership.tenant_id,
                RunEvent.type == event_type,
            ).order_by(RunEvent.seq.desc()).limit(1)
        )
        if confirmation_event is not None:
            data = (
                confirmation_event.data if confirmation_status == "pending"
                else (active_run.pending_confirmation.get("display_payload") or {})
            )
            pending_confirmation = PendingChatConfirmation(
                run_id=active_run.id,
                user_message_id=next((m.id for m in rows if m.role == "user" and m.run_id == active_run.id), None),
                seq=confirmation_event.seq, status=confirmation_status, tool=data.get("tool"),
                confirmation_seq=int(active_run.pending_confirmation.get("seq") or 0),
                description=data.get("description"), arguments=data.get("arguments"),
                steps=data.get("steps") or [], write_steps=data.get("write_steps") or [],
            )
    return MessageList(
        conversation=entry,
        pending_confirmation=pending_confirmation,
        messages=[
            MessageEntry(
                id=m.id, seq=m.seq, role=m.role, content=m.content, created_at=m.created_at, feedback=m.feedback,
                citations=[CitationEntry(document=c.get("document_name"), snippet=c.get("snippet"), kind=c.get("kind", "document")) for c in (m.citations or [])],
                attachments=attachments_by_message.get(m.id, []),
            )
            for m in rows
        ],
    )


@router.put("/portal/me/conversations/{conversation_id}/messages/{message_id}/feedback", response_model=MessageEntry)
def rate_message(
    conversation_id: UUID, message_id: UUID, payload: FeedbackBody,
    membership: Membership = seat, _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> MessageEntry:
    """Thumbs up / down on an answer of the employee's own conversation; feeds the portal's satisfaction metric (T-147)."""
    conversation = _conversation(db, membership, conversation_id)
    message = db.get(Message, message_id)
    if message is None or message.conversation_id != conversation.id or message.role != "assistant":
        raise ApiError(404, *NOT_FOUND)
    message.feedback = payload.value
    db.commit()
    return MessageEntry(id=message.id, seq=message.seq, role=message.role, content=message.content, created_at=message.created_at, feedback=message.feedback)


@router.patch("/portal/me/conversations/{conversation_id}", response_model=ConversationEntry)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationPatch,
    membership: Membership = seat,
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ConversationEntry:
    conversation = _conversation(db, membership, conversation_id)
    if payload.title is not None:
        if not payload.title.strip():
            raise ApiError(422, "validation_error", "标题不能为空")
        conversation.title = payload.title.strip()
    if payload.pinned is not None:
        _feature(db, membership, "pinned")
        conversation.pinned_at = datetime.now(UTC) if payload.pinned else None
    if payload.clear_project:
        conversation.project_id = None
    elif payload.project_id is not None:
        _feature(db, membership, "projects")
        conversation.project_id = _project(db, membership, payload.project_id).id
    entry = _entry(db, membership, conversation, _apps_by_id(db, [conversation]))
    db.commit()
    return entry


@router.delete("/portal/me/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID, membership: Membership = seat, _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> Response:
    """The employee's own delete is a soft delete; the tenant's retention policy still decides when the data is purged."""
    conversation = _conversation(db, membership, conversation_id)
    conversation.deleted_at = datetime.now(UTC)
    _audit(db, membership, "portal_conversation.deleted", {"conversation_id": str(conversation.id)})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Sending a message: the real runtime, never a canned answer.
# ---------------------------------------------------------------------------


def _unavailable() -> ApiError:
    return ApiError(410, "portal.app_unavailable", "该应用已下架或暂时不可用，不能继续发送消息")


def _default_agent(db: Session, membership: Membership) -> UUID:
    """The published agent the administrator chose for plain questions; without one, an app has to be chosen."""
    from zhideck import portal_agent_settings
    legacy_id = portal_agent_settings.effective(db, membership.tenant_id)["legacy_assistant_id"]
    assistant_id = UUID(legacy_id) if legacy_id else None
    usable = assistant_id is not None and db.scalar(
        select(Assistant.id).where(Assistant.id == assistant_id, Assistant.tenant_id == membership.tenant_id,
                                   Assistant.deleted_at.is_(None), Assistant.status == "published")
    ) is not None
    if not usable:
        raise ApiError(422, "portal.no_default_agent", "请选择一个应用后再提问")
    return assistant_id  # type: ignore[return-value]


def _app_for_chat(db: Session, membership: Membership, app_id: UUID) -> PortalApp:
    app = db.get(PortalApp, app_id)
    if app is None or app.deleted_at is not None or app.tenant_id != membership.tenant_id or app.status == "draft":
        raise ApiError(404, *NOT_FOUND)
    if not portal_service.in_audience(db, membership, app):
        raise ApiError(404, *NOT_FOUND)  # out of scope looks exactly like missing
    if not _app_available(db, app) or app.source_id is None or app.source_type != "agent":
        raise _unavailable()
    return app


@router.post("/portal/me/chat", response_model=ChatReply, responses={200: {"content": {"text/event-stream": {}}}})
def chat(
    payload: ChatRequest,
    membership: Membership = seat,
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    if payload.stream and payload.client_message_id is not None:
        from zhideck.api.cross_end import stream_portal_send

        return stream_portal_send(db, membership, payload, payload.client_message_id)
    return run_chat(payload, membership, db)


def run_chat(payload: ChatRequest, membership: Membership, db: Session, *, on_user_message: Callable[[Message], None] | None = None):
    """The body of the portal chat. ``on_user_message`` runs in the runtime's own transaction right after the user message is stored,
    so a caller (cross-end send, 052 F04) can record that the message was taken in the same commit that stores it."""
    existing = _conversation(db, membership, payload.conversation_id) if payload.conversation_id is not None else None
    app_id = payload.app_id
    if app_id is None and existing is not None:
        app_id = existing.portal_app_id  # continuing a conversation: it keeps the app it began with (none: the default agent)
    builtin = False
    frozen_version_id = None
    if app_id is not None:
        app = _app_for_chat(db, membership, app_id)
        if existing is not None and existing.portal_app_id != app.id:
            raise ApiError(404, *NOT_FOUND)
        source_id = app.source_id
    else:
        # Just asking: no app chosen, so the portal's default agent answers.
        if existing is not None and existing.portal_app_id is not None:
            raise ApiError(404, *NOT_FOUND)
        from zhideck import portal_agent_settings
        config = portal_agent_settings.effective(db, membership.tenant_id)
        old_settings, _ = portal_service.load_settings(db, membership.tenant_id)
        if existing is not None:
            if existing.portal_agent_snapshot is None:
                raise ApiError(409, "portal.legacy_origin_unknown", "无法可靠还原历史默认入口，请新建对话")
            builtin = existing.portal_agent_snapshot.get("kind", "builtin") == "builtin"
            source_id = existing.assistant_id
            if not builtin:
                frozen_version_id = UUID(existing.portal_agent_snapshot["assistant_version_id"]) if existing.portal_agent_snapshot.get("assistant_version_id") else None
                if frozen_version_id is None:
                    raise ApiError(409, "portal.legacy_version_unknown", "无法还原历史会话版本，请新建对话")
        else:
            builtin = config["mode"] == "builtin" or (config["mode"] is None and old_settings.default_assistant_id is None)
            source_id = None if builtin else _default_agent(db, membership)
        app = None
    project = None
    if payload.project_id is not None and payload.conversation_id is None:
        _feature(db, membership, "projects")
        project = _project(db, membership, payload.project_id)
    tenant = db.get(Tenant, membership.tenant_id)
    agent_snapshot = None
    if builtin:
        from zhideck.portal_agent_runtime import target_for
        target, agent_snapshot = target_for(db, membership, existing, payload.message)
    else:
        target = resolve_target(db, tenant, source_id, "production", payload.message, frozen_version_id=frozen_version_id)
        if app is None:
            agent_snapshot = {"kind": "legacy_assistant", "assistant_version_id": str(target.version_id)}
    attachment_context = ""
    attachments: list[PortalAttachment] = []
    if payload.attachment_ids:
        _feature(db, membership, "file_upload")
        attachment_context, attachments = portal_attachments.load_for_chat(
            db, membership, payload.attachment_ids, target.dsl.limits.max_input_chars - len(payload.message),
        )
        if len(payload.message) + len(attachment_context) > target.dsl.limits.max_input_chars:
            raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
    title = " ".join(payload.message.split())[:TITLE_MAX]

    def prepare(conversation: Conversation) -> None:
        conversation.portal_agent_snapshot = agent_snapshot
        conversation.title, conversation.portal_app_id = title, app.id if app is not None else None
        conversation.project_id = project.id if project is not None else None

    from zhideck.models import User

    user = db.get(User, membership.user_id)
    def link_attachments(user_message: Message) -> None:
        portal_attachments.link_to_message(attachments, user_message)
        if attachments:
            _audit(db, membership, "portal_attachment.attached", {
                "message_id": str(user_message.id), "attachment_count": str(len(attachments)),
            })

    def on_message(user_message: Message) -> None:
        link_attachments(user_message)
        if on_user_message is not None:
            on_user_message(user_message)

    run, conversation = start_chat(
        db, target, source="portal", channel_type="portal", channel_instance_id=None, external_id=str(membership.user_id),
        end_user_name=user.display_name if user else None, message=payload.message, message_context=attachment_context or None,
        on_user_message=on_message, conversation_id=payload.conversation_id, on_create=prepare,
    )
    if project is not None:
        project.last_used_at = datetime.now(UTC)
        db.commit()
    timeout = target.dsl.limits.timeout_seconds
    if payload.stream:
        return StreamingResponse(
            relay_events(db.get_bind(), run.id, conversation.id, timeout_seconds=timeout),
            media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    reply = wait_for_reply(db.get_bind(), run.id, timeout_seconds=timeout)
    return ChatReply(conversation_id=conversation.id, run_id=run.id, message={"role": "assistant", "content": reply["content"]}, usage=reply["usage"])


@router.post("/portal/me/chat/{run_id}/confirm", response_model=ChatConfirmationResponse)
def confirm_chat(
    run_id: UUID,
    payload: ChatConfirmation,
    membership: Membership = seat,
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ChatConfirmationResponse:
    """Approve or reject the write an employee's chat paused on. The stream that carried ``confirmation_required``
    stays open and continues with the answer after approval."""
    run = db.scalar(
        select(Run)
        .where(Run.id == run_id, Run.tenant_id == membership.tenant_id, Run.source == "portal")
        .with_for_update()
    )
    if run is None or run.conversation_id is None:
        raise ApiError(404, *NOT_FOUND)
    _conversation(db, membership, run.conversation_id)
    resolve_confirmation(
        db, run, approved=payload.approved, confirmation_seq=payload.confirmation_seq, actor_user_id=membership.user_id,
    )
    db.refresh(run)
    return ChatConfirmationResponse(status=run.status)


@router.get("/portal/me/chat/{run_id}/events")
def chat_run_events(
    run_id: UUID,
    after_seq: int = Query(default=0, ge=0),
    membership: Membership = seat,
    db: Session = Depends(get_db),
) -> StreamingResponse:
    run = db.scalar(
        select(Run).where(
            Run.id == run_id, Run.tenant_id == membership.tenant_id, Run.source == "portal",
        )
    )
    if run is None or run.conversation_id is None:
        raise ApiError(404, *NOT_FOUND)
    conversation = _conversation(db, membership, run.conversation_id)
    bind = db.get_bind()
    return StreamingResponse(
        relay_events(
            bind, run.id, conversation.id,
            timeout_seconds=int((run.config.get("limits") or {}).get("timeout_seconds") or 120),
            after_seq=after_seq,
        ),
        media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Projects.
# ---------------------------------------------------------------------------


def _project_entry(db: Session, membership: Membership, project: PortalProject) -> ProjectEntry:
    count = db.scalar(_own_conversations(db, membership).where(Conversation.project_id == project.id).with_only_columns(func.count())) or 0
    return ProjectEntry(
        id=project.id, name=project.name, description=project.description, conversation_count=count,
        updated_at=project.updated_at, last_used_at=project.last_used_at,
    )


def _projects_enabled(membership: Membership = seat, db: Session = Depends(get_db)) -> Membership:
    _feature(db, membership, "projects")
    return membership


@router.get("/portal/me/projects", response_model=list[ProjectEntry])
def list_projects(membership: Membership = Depends(_projects_enabled), db: Session = Depends(get_db)) -> list[ProjectEntry]:
    rows = db.scalars(
        select(PortalProject).where(
            PortalProject.tenant_id == membership.tenant_id, PortalProject.user_id == membership.user_id, PortalProject.deleted_at.is_(None)
        ).order_by(PortalProject.updated_at.desc(), PortalProject.id)
    )
    return [_project_entry(db, membership, p) for p in rows]


@router.post("/portal/me/projects", response_model=ProjectEntry, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectBody, membership: Membership = Depends(_projects_enabled), _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> ProjectEntry:
    project = PortalProject(tenant_id=membership.tenant_id, user_id=membership.user_id, name=payload.name, description=payload.description.strip())
    db.add(project)
    db.flush()
    _audit(db, membership, "portal_project.created", {"project_id": str(project.id)})
    entry = _project_entry(db, membership, project)
    db.commit()
    return entry


@router.get("/portal/me/projects/{project_id}", response_model=ProjectDetail)
def get_project(project_id: UUID, membership: Membership = Depends(_projects_enabled), db: Session = Depends(get_db)) -> ProjectDetail:
    project = _project(db, membership, project_id)
    rows = list(
        db.scalars(
            _own_conversations(db, membership).where(Conversation.project_id == project.id)
            .order_by(Conversation.pinned_at.is_(None), Conversation.pinned_at.desc(), Conversation.last_active_at.desc())
        )
    )
    apps = _apps_by_id(db, rows)
    entries = [e for e in (_entry(db, membership, c, apps) for c in rows) if not _hidden(db, membership, e)]
    return ProjectDetail(**_project_entry(db, membership, project).model_dump(), conversations=entries)


@router.patch("/portal/me/projects/{project_id}", response_model=ProjectEntry)
def update_project(
    project_id: UUID, payload: ProjectBody, membership: Membership = Depends(_projects_enabled),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> ProjectEntry:
    project = _project(db, membership, project_id)
    project.name, project.description = payload.name, payload.description.strip()
    _audit(db, membership, "portal_project.updated", {"project_id": str(project.id)})
    db.flush()
    entry = _project_entry(db, membership, project)
    db.commit()
    return entry


@router.delete("/portal/me/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: UUID, membership: Membership = Depends(_projects_enabled), _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> Response:
    """Deleting a project keeps its conversations — they just leave the project."""
    project = _project(db, membership, project_id)
    for conversation in db.scalars(select(Conversation).where(Conversation.project_id == project.id, Conversation.tenant_id == membership.tenant_id)):
        conversation.project_id = None
    project.deleted_at = datetime.now(UTC)
    _audit(db, membership, "portal_project.deleted", {"project_id": str(project.id)})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
