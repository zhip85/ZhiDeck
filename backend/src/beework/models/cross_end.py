'''Cross-end session, confirmation and audit-correlation tables (T-187/SV-02, PLAN 3.2 and 3.3).

A cross-end ``session_id`` *is* the conversation id of T-143: messages keep living in ``conversations`` / ``messages`` and are ordered by
``messages.seq``. These tables add what the two ends must agree on: the idempotency of a send, the single server-side state of a device
action confirmation, and the link from audit events to a task.
'''

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import AUDIT_ACTION_DESCRIPTIONS, Base, utc_now
from beework.models.mixins import TenantOwnedMixin, TimestampMixin

AUDIT_ACTION_DESCRIPTIONS.update({
    'cross_end.session_started': '跨端会话已创建',
    'cross_end.message_sent': '跨端会话消息已发送',
    'cross_end.session_denied': '拒绝访问他人的跨端会话',
    'cross_end.task_submitted': '任务已提交（跨端审计）',
    'cross_end.task_dispatched': '任务已下发（跨端审计）',
    'cross_end.task_started': '设备开始执行任务（跨端审计）',
    'cross_end.task_executed': '设备已执行动作（跨端审计）',
    'cross_end.task_result': '任务结果已回传（跨端审计）',
    'cross_end.confirmation_requested': '动作待确认',
    'cross_end.confirmation_approved': '确认已批准',
    'cross_end.confirmation_rejected': '确认已拒绝',
    'cross_end.confirmation_revoked': '确认因撤权置为已撤销',
    'cross_end.confirmation_expired': '确认已过期',
    'cross_end.confirmation_request_rejected': '拒绝与已有确认冲突的确认请求',
    'cross_end.confirmation_decision_rejected': '拒绝后到或无效的确认决策',
    'cross_end.voucher_rejected': '拒绝执行前确认凭证校验',
    'cross_end.event_rejected': '拒绝与已有事件冲突的审计回传',
})


class CrossEndMessageKey(Base, TenantOwnedMixin, TimestampMixin):
    '''Idempotency of a send: the same (user, client_message_id) never runs the runtime twice.'''

    __tablename__ = 'cross_end_message_keys'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'user_id', 'client_message_id', name='uq_cross_end_message_keys_client'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    client_message_id: Mapped[str] = mapped_column(String(80), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('conversations.id', ondelete='SET NULL'))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')  # pending | done | accepted
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    user_seq: Mapped[int | None] = mapped_column(Integer)
    reply_seq: Mapped[int | None] = mapped_column(Integer)


class CrossEndConfirmation(Base, TenantOwnedMixin, TimestampMixin):
    '''The single server-side state of one device action confirmation (PLAN 3.2). The voucher is this row once it is approved:
    it is bound to tenant, user, device, task, attempt and the digest of the normalised action, and it has a validity period.'''

    __tablename__ = 'cross_end_confirmations'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'task_id', 'attempt', name='uq_cross_end_confirmations_attempt'),
        Index('ix_cross_end_confirmations_owner', 'tenant_id', 'user_id', 'status'),
        Index('ix_cross_end_confirmations_session', 'session_id'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)  # the confirmation_id
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    device_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('conversations.id', ondelete='SET NULL'))
    action_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    action_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False, default='')
    confirm_level: Mapped[str] = mapped_column(String(2), nullable=False, default='L2')
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')  # pending | approved | rejected | revoked | expired
    decided_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'))
    decided_source: Mapped[str | None] = mapped_column(String(16))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(40))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TaskAuditLink(Base, TenantOwnedMixin):
    '''Links an audit event to a task: the events of one task_id (correlation_id) are merged into one task audit (PLAN 3.2).
    ``owner_user_id`` is the employee the task belongs to; ``event_key`` makes a client report idempotent.'''

    __tablename__ = 'task_audit_links'
    __table_args__ = (
        UniqueConstraint('audit_event_id', name='uq_task_audit_links_audit_event'),
        UniqueConstraint('tenant_id', 'task_id', 'source', 'event_key', name='uq_task_audit_links_event_key'),
        Index('ix_task_audit_links_task', 'tenant_id', 'task_id', 'created_at'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    audit_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('audit_events.id', ondelete='CASCADE'), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # portal | workbench | server
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    attempt: Mapped[int | None] = mapped_column(Integer)
    confirmation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    event_key: Mapped[str | None] = mapped_column(String(80))
    payload_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
