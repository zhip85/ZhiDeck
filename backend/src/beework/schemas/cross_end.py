'''Request and response bodies of the cross-end session, confirmation and task-audit API (T-187/SV-02).'''

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

ClientKey = Annotated[str, StringConstraints(min_length=8, max_length=80, pattern='^[A-Za-z0-9._:-]+$')]
ActionKind = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern='^[a-z][a-z0-9_.-]*$')]


class SendRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    client_message_id: ClientKey  # the idempotency key of this send; a retry with the same key never runs the agent twice
    app_id: UUID | None = None  # omitted: the app the session began with (or the portal default agent for a new session)
    project_id: UUID | None = None  # only for a new session

    @field_validator('message')
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('消息不能为空')
        return value


class SendReply(BaseModel):
    session_id: UUID
    run_id: UUID
    user_seq: int | None
    reply_seq: int | None
    message: dict
    usage: dict
    replayed: bool = False


class SessionEntry(BaseModel):
    session_id: UUID
    title: str
    app_id: UUID | None
    last_active_at: datetime
    last_seq: int
    pending_confirmations: int


class SessionMessage(BaseModel):
    id: UUID
    seq: int
    role: str
    content: str
    run_id: UUID | None
    created_at: datetime


class ActionSpec(BaseModel):
    kind: ActionKind
    params: dict[str, Any] = Field(default_factory=dict)
    target: str | None = Field(default=None, max_length=500)


class ConfirmationCreate(BaseModel):
    task_id: UUID
    attempt: int = Field(ge=1, le=1000, strict=True)
    device_id: UUID
    session_id: UUID | None = None
    action: ActionSpec
    confirm_level: Literal['L2'] = 'L2'  # confirm_level L3 is always refused and L0/L1 need no voucher (PLAN 3.3)
    summary: str = Field(default='', max_length=300)
    expires_in_seconds: int = Field(default=900, ge=30, le=86400)
    source: Literal['portal', 'workbench'] = 'workbench'


class ConfirmationEntry(BaseModel):
    id: UUID
    task_id: UUID
    attempt: int
    device_id: UUID
    session_id: UUID | None
    action_kind: str
    action_digest: str
    summary: str
    confirm_level: str
    status: str
    decided_source: str | None
    decided_at: datetime | None
    revoked_reason: str | None
    expires_at: datetime
    created_at: datetime


class ConfirmationReply(BaseModel):
    confirmation: ConfirmationEntry
    replayed: bool = False


class DecisionRequest(BaseModel):
    decision: Literal['approve', 'reject']
    source: Literal['portal', 'workbench']


class VerifyRequest(BaseModel):
    device_id: UUID
    task_id: UUID
    attempt: int = Field(ge=1, le=1000, strict=True)
    action: ActionSpec


class VerifyReply(BaseModel):
    valid: bool
    confirmation: ConfirmationEntry


class ActiveRun(BaseModel):
    run_id: UUID
    status: str


class SessionMessages(BaseModel):
    session_id: UUID
    last_seq: int
    has_more: bool
    messages: list[SessionMessage]
    confirmations: list[ConfirmationEntry]
    active_run: ActiveRun | None = None


class AuditIngest(BaseModel):
    # Only what a device or a client really observed is reportable; confirmation and voucher events are written by the server only.
    stage: Literal['task_submitted', 'task_dispatched', 'task_started', 'task_executed', 'task_result']
    source: Literal['portal', 'workbench']
    event_key: ClientKey  # a retry of the same report carries the same key
    attempt: int | None = Field(default=None, ge=1, le=1000, strict=True)
    confirmation_id: UUID | None = None
    details: dict[str, str] = Field(default_factory=dict)

    @field_validator('details')
    @classmethod
    def small_details(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 20 or any(len(k) > 40 or len(v) > 500 for k, v in value.items()):
            raise ValueError('details 过多或过长')
        return value


class TaskAuditEntry(BaseModel):
    seq: int
    action: str
    stage: str
    source: str
    attempt: int | None
    confirmation_id: UUID | None
    actor_user_id: UUID | None
    result: str
    details: dict[str, str]
    created_at: datetime


class TaskAuditResponse(BaseModel):
    task_id: UUID
    correlation_id: str
    total: int
    items: list[TaskAuditEntry]


class AuditIngestReply(BaseModel):
    entry: TaskAuditEntry
    replayed: bool = False
