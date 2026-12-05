'''Cross-device task protocol tables (T-188/SV-01, PLAN 3.2 and 3.4).

``workbench_devices`` is the minimal device reference SV-01 needs: owner, state, channel token, presence and the
per-device delivery sequence. The device licence, certificate issue and revocation API stays with T-203/BC-01-A, which
extends this table by migration instead of replacing it.
'''

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import AUDIT_ACTION_DESCRIPTIONS, Base, utc_now
from beework.models.mixins import TenantOwnedMixin, TimestampMixin

AUDIT_ACTION_DESCRIPTIONS.update({
    'device_task.device_registered': '登记设备（任务协议）',
    'device_task.device_token_rotated': '轮换设备通道令牌',
    'device_task.device_revoked': '吊销设备（任务协议）',
    'device_task.submitted': '提交跨端任务',
    'device_task.submit_rejected': '拒绝跨端任务提交',
    'device_task.queued': '跨端任务转为已排队',
    'device_task.dispatched': '跨端任务已下发到设备',
    'device_task.confirmation_required': '设备请求确认',
    'device_task.started': '设备开始执行任务',
    'device_task.result_recorded': '记录任务执行结果',
    'device_task.needs_review': '任务进入待核对',
    'device_task.rejected': '任务已拒绝',
    'device_task.cancelled': '取消跨端任务',
    'device_task.expired': '排队任务已过期',
    'device_task.event_rejected': '拒绝设备回传的任务事件',
})


class WorkbenchDevice(Base, TenantOwnedMixin, TimestampMixin):
    '''A Workbench device of an employee, as far as the task protocol needs it.'''

    __tablename__ = 'workbench_devices'
    __table_args__ = (
        UniqueConstraint('id', 'tenant_id', name='uq_workbench_devices_id_tenant'),
        UniqueConstraint('token_hash', name='uq_workbench_devices_token_hash'),
        Index('ix_workbench_devices_tenant_user', 'tenant_id', 'user_id'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='active')  # active | revoked
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # sha256 of the channel token; None once revoked
    next_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # last device_seq handed out
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeviceTask(Base, TenantOwnedMixin, TimestampMixin):
    '''One cross-device task: submitted by the portal or a Workbench, executed by exactly one target device.'''

    __tablename__ = 'device_tasks'
    __table_args__ = (
        ForeignKeyConstraint(
            ['device_id', 'tenant_id'],
            ['workbench_devices.id', 'workbench_devices.tenant_id'],
            ondelete='RESTRICT',
            name='fk_device_tasks_device_same_tenant',
        ),
        UniqueConstraint('id', 'tenant_id', name='uq_device_tasks_id_tenant'),
        UniqueConstraint('tenant_id', 'user_id', 'idempotency_key', name='uq_device_tasks_idempotency'),
        Index('ix_device_tasks_device_seq', 'device_id', 'device_seq'),
        Index('ix_device_tasks_status_expires', 'status', 'expires_at'),
        Index('ix_device_tasks_user_created', 'tenant_id', 'user_id', 'created_at'),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # portal | workbench
    device_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    device_seq: Mapped[int] = mapped_column(Integer, nullable=False)  # per-device delivery order; last_ack_seq refers to it
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    state_machine_version: Mapped[str] = mapped_column(String(8), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confirm_level: Mapped[str] = mapped_column(String(2), nullable=False)  # confirmation level L0-L2 (L3 is never dispatched)
    action_digest: Mapped[str] = mapped_column(String(64), nullable=False)  # device + kind + normalized params (SV-02 binds to it)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)  # action + confirm level, for idempotency
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    terminal_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DeviceTaskEvent(Base, TenantOwnedMixin):
    '''An event the device reported, deduplicated by (task_id, attempt, seq); at most one terminal per (task_id, attempt).'''

    __tablename__ = 'device_task_events'
    __table_args__ = (
        ForeignKeyConstraint(
            ['task_id', 'tenant_id'],
            ['device_tasks.id', 'device_tasks.tenant_id'],
            ondelete='CASCADE',
            name='fk_device_task_events_task_same_tenant',
        ),
        UniqueConstraint('task_id', 'attempt', 'seq', name='uq_device_task_events_key'),
        Index(
            'uq_device_task_events_terminal',
            'task_id',
            'attempt',
            unique=True,
            postgresql_where=text('terminal'),
            sqlite_where=text('terminal'),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(24), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    terminal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ack: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # the acknowledgement returned the first time
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
