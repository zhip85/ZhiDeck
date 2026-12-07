'''Cross-end sessions, device-action confirmations and merged task audit (T-187/SV-02, PLAN 3.2 and 3.3).

A cross-end ``session_id`` is the portal conversation of T-143, so Workbench and the portal read and write the same messages in the
same ``seq`` order. Rules of access: another employee's session is 403 (and is audited), another tenant's, a missing or a deleted one
is 404. Another employee's or tenant's confirmation and task are plain 404s. Every write needs CSRF.
'''

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework import cross_end_service as service
from beework import portal_service
from beework.api import portal_chat
from beework.api.conventions import ApiError, Page, Pagination, get_pagination, paginate
from beework.auth import get_tenant_membership, require_csrf
from beework.db import get_db
from beework.models import AuditEvent, Membership
from beework.models.conversations import Conversation, Message
from beework.models.cross_end import CrossEndConfirmation, CrossEndMessageKey
from beework.models.runtime import Run
from beework.schemas.cross_end import (
    ActiveRun,
    AuditIngest,
    AuditIngestReply,
    ConfirmationCreate,
    ConfirmationEntry,
    ConfirmationReply,
    DecisionRequest,
    SendReply,
    SendRequest,
    SessionEntry,
    SessionMessage,
    SessionMessages,
    TaskAuditEntry,
    TaskAuditResponse,
    VerifyReply,
    VerifyRequest,
)
from beework.schemas.portal_chat import ChatRequest

router = APIRouter(prefix='/cross-end', tags=['cross-end'])
seat = Depends(portal_service.require_portal_seat)
NOT_FOUND = ('not_found', '未找到指定内容')
STALE_PENDING = timedelta(minutes=10)
OPEN_RUN = ('queued', 'running', 'awaiting')


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# -- sessions ----------------------------------------------------------------------------------------------

def _session(db: Session, membership: Membership, session_id: UUID) -> Conversation:
    conversation = db.get(Conversation, session_id)
    if (
        conversation is None or conversation.tenant_id != membership.tenant_id or conversation.source != 'portal'
        or conversation.deleted_at is not None
    ):
        raise ApiError(404, *NOT_FOUND)
    end_user = portal_chat._end_user(db, membership)
    if end_user is None or conversation.end_user_id != end_user.id:
        db.add(AuditEvent(
            tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action='cross_end.session_denied', result='failure',
            details={'session_id': str(session_id)},
        ))
        db.commit()
        raise ApiError(403, 'cross_end.session_forbidden', '无权访问该会话')
    return conversation


def _last_seq(db: Session, session_id: UUID) -> int:
    return db.scalar(select(func.max(Message.seq)).where(Message.conversation_id == session_id, Message.role.in_(('user', 'assistant')))) or 0


def _session_entry(db: Session, conversation: Conversation) -> SessionEntry:
    now = datetime.now(UTC)
    pending = db.scalar(select(func.count()).select_from(CrossEndConfirmation).where(
        CrossEndConfirmation.session_id == conversation.id, CrossEndConfirmation.status == service.PENDING,
        CrossEndConfirmation.expires_at > now,
    )) or 0
    return SessionEntry(
        session_id=conversation.id, title=conversation.title or '新对话', app_id=conversation.portal_app_id,
        last_active_at=conversation.last_active_at, last_seq=_last_seq(db, conversation.id), pending_confirmations=pending,
    )


@router.get('/sessions', response_model=Page[SessionEntry])
def list_sessions(
    pagination: Pagination = Depends(get_pagination), membership: Membership = seat, db: Session = Depends(get_db),
) -> Page[SessionEntry]:
    statement = portal_chat._own_conversations(db, membership).order_by(Conversation.last_active_at.desc(), Conversation.id)
    items, total = paginate(db, statement, pagination)
    return Page[SessionEntry](
        items=[_session_entry(db, c) for c in items], total=total, limit=pagination.limit, offset=pagination.offset,
    )


@router.get('/sessions/{session_id}/messages', response_model=SessionMessages)
def session_messages(
    session_id: UUID,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    membership: Membership = seat,
    db: Session = Depends(get_db),
) -> SessionMessages:
    '''Messages after a cursor in server ``seq`` order: both ends resume from the last seq they saw, nothing is missed or repeated.'''
    conversation = _session(db, membership, session_id)
    rows = list(db.scalars(
        select(Message).where(
            Message.conversation_id == conversation.id, Message.role.in_(('user', 'assistant')), Message.seq > after_seq,
        ).order_by(Message.seq).limit(limit + 1)
    ))
    has_more = len(rows) > limit
    rows = rows[:limit]
    confirmations = db.scalars(
        select(CrossEndConfirmation).where(
            CrossEndConfirmation.tenant_id == membership.tenant_id, CrossEndConfirmation.user_id == membership.user_id,
            CrossEndConfirmation.session_id == conversation.id,
        ).order_by(CrossEndConfirmation.created_at, CrossEndConfirmation.id)
    )
    run = db.scalar(
        select(Run).where(Run.conversation_id == conversation.id, Run.tenant_id == membership.tenant_id, Run.status.in_(OPEN_RUN))
        .order_by(Run.created_at.desc()).limit(1)
    )
    return SessionMessages(
        session_id=conversation.id, last_seq=rows[-1].seq if rows else after_seq, has_more=has_more,
        messages=[
            SessionMessage(id=m.id, seq=m.seq, role=m.role, content=m.content, run_id=m.run_id, created_at=m.created_at)
            for m in rows
        ],
        confirmations=[_confirmation_entry(c) for c in confirmations],
        active_run=ActiveRun(run_id=run.id, status=run.status) if run is not None else None,
    )


def _request_hash(payload: ChatRequest) -> str:
    fields = [str(payload.conversation_id), payload.message, str(payload.app_id), str(payload.project_id)]
    if payload.attachment_ids:
        fields.extend(str(attachment_id) for attachment_id in payload.attachment_ids)
    canonical = json.dumps(fields, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _replay(db: Session, key: CrossEndMessageKey) -> SendReply:
    reply = db.scalar(select(Message).where(Message.conversation_id == key.session_id, Message.seq == key.reply_seq)) if key.reply_seq else None
    return SendReply(
        session_id=key.session_id, run_id=key.run_id, user_seq=key.user_seq, reply_seq=key.reply_seq,
        message={'role': 'assistant', 'content': reply.content if reply is not None else ''}, usage={}, replayed=True,
    )


def _recover(db: Session, key: CrossEndMessageKey) -> SendReply | None:
    '''A key the runtime took (marked in the very commit that stored the message) whose send never finished, e.g. the process died
    while waiting: once the reply exists it is completed from the stored messages, and the message is never run again (052 F04).'''
    reply = db.scalar(
        select(Message).where(Message.conversation_id == key.session_id, Message.run_id == key.run_id, Message.role == 'assistant')
        .order_by(Message.seq.desc()).limit(1)
    )
    if reply is None:
        return None
    key.reply_seq, key.status = reply.seq, 'done'
    db.commit()
    return _replay(db, key)


def _claim_key(
    db: Session, membership: Membership, client_message_id: str, request_hash: str, *, stream: bool = False,
) -> tuple[CrossEndMessageKey | None, SendReply | None]:
    '''Reserve the client_message_id, or answer from the earlier send that already holds it.'''
    for _ in range(3):
        existing = db.scalar(select(CrossEndMessageKey).where(
            CrossEndMessageKey.tenant_id == membership.tenant_id, CrossEndMessageKey.user_id == membership.user_id,
            CrossEndMessageKey.client_message_id == client_message_id,
        ).execution_options(populate_existing=True))
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ApiError(409, 'cross_end.idempotency_conflict', '该 client_message_id 已用于不同内容的消息')
            if existing.status == 'done' or (stream and existing.status == 'accepted'):
                return None, _replay(db, existing)
            if existing.status == 'accepted':
                recovered = _recover(db, existing)
                if recovered is not None:
                    return None, recovered
                raise ApiError(409, 'cross_end.send_accepted', '该消息已交给智能体处理，请读取会话消息获取结果，不要重发')
            if datetime.now(UTC) - _aware(existing.updated_at) < STALE_PENDING:
                raise ApiError(409, 'cross_end.send_in_progress', '该消息正在处理中')
            # A send that never finished (the process died): free the key. Only a row that is still ``pending`` is freed, in one
            # statement, so it cannot race the original send moving the same row to ``accepted`` (055 F04): whichever statement
            # runs second sees the other's result, and the loop reads the key again either way.
            db.execute(delete(CrossEndMessageKey).where(CrossEndMessageKey.id == existing.id, CrossEndMessageKey.status == 'pending'))
            db.commit()
            continue
        key = CrossEndMessageKey(
            tenant_id=membership.tenant_id, user_id=membership.user_id, client_message_id=client_message_id,
            request_hash=request_hash, status='pending',
        )
        try:
            with db.begin_nested():
                db.add(key)
                db.flush()
        except IntegrityError:
            continue
        db.commit()
        return key, None
    raise ApiError(409, 'cross_end.send_in_progress', '该消息正在处理中')


def _run_claimed_chat(db: Session, membership: Membership, payload: ChatRequest, key_id: UUID):
    def accept(user_message: Message) -> None:
        # Store the key in the same transaction as the message and run, before any reply goes to the client.
        taken = db.execute(
            update(CrossEndMessageKey).where(CrossEndMessageKey.id == key_id, CrossEndMessageKey.status == 'pending').values(
                status='accepted', session_id=user_message.conversation_id, run_id=user_message.run_id, user_seq=user_message.seq,
            ).execution_options(synchronize_session=False)
        )
        if taken.rowcount != 1:
            raise ApiError(409, 'cross_end.send_in_progress', '该消息正在处理中')
        db.add(AuditEvent(
            tenant_id=membership.tenant_id, actor_user_id=membership.user_id,
            action='cross_end.session_started' if payload.conversation_id is None else 'cross_end.message_sent',
            details={'session_id': str(user_message.conversation_id), 'run_id': str(user_message.run_id)},
        ))

    try:
        return portal_chat.run_chat(payload, membership, db, on_user_message=accept)
    except ApiError:
        db.rollback()
        held = db.get(CrossEndMessageKey, key_id)
        if held is not None and held.status == 'pending':
            db.delete(held)
            db.commit()
        raise


def stream_portal_send(db: Session, membership: Membership, payload: ChatRequest, client_message_id: str) -> StreamingResponse:
    if payload.conversation_id is not None:
        portal_chat._conversation(db, membership, payload.conversation_id)
    key, replay = _claim_key(db, membership, client_message_id, _request_hash(payload), stream=True)
    if replay is not None:
        return portal_chat.chat_run_events(replay.run_id, after_seq=0, membership=membership, db=db)
    return _run_claimed_chat(db, membership, payload, key.id)


def _send(db: Session, membership: Membership, payload: SendRequest, session_id: UUID | None) -> SendReply:
    chat = ChatRequest(
        app_id=payload.app_id, message=payload.message, conversation_id=session_id, project_id=payload.project_id, stream=False,
    )
    key, replay = _claim_key(db, membership, payload.client_message_id, _request_hash(chat))
    if replay is not None:
        return replay
    key_id = key.id
    reply = _run_claimed_chat(db, membership, chat, key_id)
    assistant = db.scalar(
        select(Message).where(Message.conversation_id == reply.conversation_id, Message.run_id == reply.run_id, Message.role == 'assistant')
        .order_by(Message.seq.desc()).limit(1)
    )
    held = db.get(CrossEndMessageKey, key_id)
    db.refresh(held)
    held.reply_seq = assistant.seq if assistant else None
    held.status = 'done'
    db.commit()
    return SendReply(
        session_id=reply.conversation_id, run_id=reply.run_id, user_seq=held.user_seq, reply_seq=held.reply_seq, message=reply.message,
        usage=reply.usage,
    )


@router.post('/sessions', response_model=SendReply)
def start_session(
    payload: SendRequest, membership: Membership = seat, _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> SendReply:
    '''Begin a session with its first message from either end. The same client_message_id never creates a second session.'''
    return _send(db, membership, payload, None)


@router.post('/sessions/{session_id}/messages', response_model=SendReply)
def continue_session(
    session_id: UUID, payload: SendRequest, membership: Membership = seat, _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> SendReply:
    _session(db, membership, session_id)
    return _send(db, membership, payload, session_id)


# -- confirmations -----------------------------------------------------------------------------------------

def _confirmation_entry(confirmation: CrossEndConfirmation) -> ConfirmationEntry:
    return ConfirmationEntry(
        id=confirmation.id, task_id=confirmation.task_id, attempt=confirmation.attempt, device_id=confirmation.device_id,
        session_id=confirmation.session_id, action_kind=confirmation.action_kind, action_digest=confirmation.action_digest,
        summary=confirmation.summary, confirm_level=confirmation.confirm_level, status=service.effective_status(confirmation),
        decided_source=confirmation.decided_source, decided_at=confirmation.decided_at, revoked_reason=confirmation.revoked_reason,
        expires_at=confirmation.expires_at, created_at=confirmation.created_at,
    )


@router.post('/confirmations', response_model=ConfirmationReply)
def create_confirmation(
    payload: ConfirmationCreate, response: Response, membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> ConfirmationReply:
    '''Register the confirmation a device action needs. One per (task_id, attempt): the same request again returns it unchanged.'''
    if payload.session_id is not None:
        _session(db, membership, payload.session_id)
    confirmation, created = service.create_confirmation(
        db, tenant_id=membership.tenant_id, user_id=membership.user_id, device_id=payload.device_id, task_id=payload.task_id,
        attempt=payload.attempt, session_id=payload.session_id, kind=payload.action.kind, params=payload.action.params,
        target=payload.action.target, summary=payload.summary, confirm_level=payload.confirm_level, ttl_seconds=payload.expires_in_seconds,
        source=payload.source,
    )
    response.status_code = 201 if created else 200
    return ConfirmationReply(confirmation=_confirmation_entry(confirmation), replayed=not created)


@router.get('/confirmations', response_model=list[ConfirmationEntry])
def list_confirmations(
    status: str | None = Query(default=None, pattern='^(pending|approved|rejected|revoked|expired)$'),
    session_id: UUID | None = None,
    task_id: UUID | None = None,
    membership: Membership = Depends(get_tenant_membership),
    db: Session = Depends(get_db),
) -> list[ConfirmationEntry]:
    '''The employee's confirmations from every end: one list, one state per confirmation_id.'''
    statement = select(CrossEndConfirmation).where(
        CrossEndConfirmation.tenant_id == membership.tenant_id, CrossEndConfirmation.user_id == membership.user_id,
    )
    if session_id is not None:
        statement = statement.where(CrossEndConfirmation.session_id == session_id)
    if task_id is not None:
        statement = statement.where(CrossEndConfirmation.task_id == task_id)
    rows = db.scalars(statement.order_by(CrossEndConfirmation.created_at.desc(), CrossEndConfirmation.id).limit(200))
    entries = [_confirmation_entry(c) for c in rows]
    return [e for e in entries if status is None or e.status == status]


@router.get('/confirmations/{confirmation_id}', response_model=ConfirmationEntry)
def get_confirmation(
    confirmation_id: UUID, membership: Membership = Depends(get_tenant_membership), db: Session = Depends(get_db),
) -> ConfirmationEntry:
    return _confirmation_entry(service.get_confirmation(db, membership.tenant_id, membership.user_id, confirmation_id))


@router.post('/confirmations/{confirmation_id}/decision', response_model=ConfirmationReply)
def decide_confirmation(
    confirmation_id: UUID, payload: DecisionRequest, membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> ConfirmationReply:
    '''Approve or reject from either end. Only the first terminal decision is taken; a later one is 409 and audited.'''
    confirmation = service.decide(
        db, tenant_id=membership.tenant_id, user_id=membership.user_id, confirmation_id=confirmation_id,
        approve=payload.decision == 'approve', source=payload.source,
    )
    return ConfirmationReply(confirmation=_confirmation_entry(confirmation))


@router.post('/confirmations/{confirmation_id}/verify', response_model=VerifyReply)
def verify_confirmation(
    confirmation_id: UUID, payload: VerifyRequest, membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> VerifyReply:
    '''The device-side pre-execution check of PLAN 3.3 step 4: is this approved voucher bound to exactly this action?'''
    confirmation = service.verify_voucher(
        db, tenant_id=membership.tenant_id, user_id=membership.user_id, confirmation_id=confirmation_id, device_id=payload.device_id,
        task_id=payload.task_id, attempt=payload.attempt, kind=payload.action.kind, params=payload.action.params,
        target=payload.action.target,
    )
    return VerifyReply(valid=True, confirmation=_confirmation_entry(confirmation))


# -- merged task audit -------------------------------------------------------------------------------------

@router.post('/tasks/{task_id}/audit', response_model=AuditIngestReply)
def ingest_task_audit(
    task_id: UUID, payload: AuditIngest, membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> AuditIngestReply:
    entry, replayed = service.ingest_client_event(
        db, tenant_id=membership.tenant_id, user_id=membership.user_id, task_id=task_id, stage=payload.stage, source=payload.source,
        event_key=payload.event_key, attempt=payload.attempt, confirmation_id=payload.confirmation_id, details=payload.details,
    )
    return AuditIngestReply(entry=TaskAuditEntry(**entry), replayed=replayed)


@router.get('/tasks/{task_id}/audit', response_model=TaskAuditResponse)
def get_task_audit(
    task_id: UUID, membership: Membership = Depends(get_tenant_membership), db: Session = Depends(get_db),
) -> TaskAuditResponse:
    '''Every event of one task_id, from the portal, the device and the server, as one audit in chain order.'''
    items = service.task_audit(db, membership.tenant_id, membership.user_id, task_id)
    return TaskAuditResponse(
        task_id=task_id, correlation_id=str(task_id), total=len(items), items=[TaskAuditEntry(**item) for item in items],
    )
