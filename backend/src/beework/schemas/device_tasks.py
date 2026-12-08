'''Request and response models of the cross-device task protocol (T-188/SV-01).'''

import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PARAMS_BYTES = 16 * 1024
MAX_PAYLOAD_BYTES = 8 * 1024
KIND_PATTERN = r'^[a-z][a-z0-9_.]{1,63}$'
KEY_PATTERN = r'^[A-Za-z0-9._:-]{8,64}$'


def _limit_size(value: dict, limit: int, label: str) -> dict:
    if len(json.dumps(value, ensure_ascii=False, separators=(',', ':'))) > limit:
        raise ValueError(f'{label}过大（上限 {limit // 1024} KB）')
    return value


class TaskAction(BaseModel):
    model_config = ConfigDict(extra='forbid')

    kind: str = Field(pattern=KIND_PATTERN)
    params: dict[str, Any]  # required: an action without its parameters is a validation failure, even when empty

    @field_validator('params')
    @classmethod
    def params_size(cls, value: dict) -> dict:
        return _limit_size(value, MAX_PARAMS_BYTES, '动作参数')


class TaskSubmitRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    device_id: UUID
    action: TaskAction
    confirm_level: Literal['L0', 'L1', 'L2', 'L3']
    idempotency_key: str = Field(pattern=KEY_PATTERN)
    source: Literal['portal', 'workbench'] = 'portal'


class TaskEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: UUID
    source: str
    kind: str
    params: dict[str, Any]
    confirm_level: str
    status: str
    status_label: str
    attempt: int
    device_seq: int
    action_digest: str
    state_machine_version: str
    created_at: datetime
    expires_at: datetime
    dispatched_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    outcome: str | None = None
    result: dict[str, Any] | None = None
    reason: str | None = None


class EventEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempt: int
    seq: int
    type: str
    payload: dict[str, Any]
    terminal: bool
    created_at: datetime


class TaskDetail(TaskEntry):
    events: list[EventEntry]


class DeviceEntry(BaseModel):
    id: UUID
    name: str
    status: str
    online: bool
    last_seen_at: datetime | None = None


class DeviceList(BaseModel):
    items: list[DeviceEntry]


class StateInfo(BaseModel):
    key: str
    label: str
    terminal: bool


class StateMachineResponse(BaseModel):
    version: str
    protocol_version: str
    states: list[StateInfo]
    transitions: dict[str, list[str]]


# -- device side ---------------------------------------------------------------------------------


class DeviceEventRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    attempt: int = Field(ge=1, le=1000)
    seq: int = Field(ge=1, le=2147483647)
    type: Literal['started', 'confirmation_required', 'progress', 'result']
    outcome: Literal['success', 'failed', 'needs_review', 'rejected'] | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=200)

    @field_validator('payload')
    @classmethod
    def payload_size(cls, value: dict) -> dict:
        return _limit_size(value, MAX_PAYLOAD_BYTES, '事件载荷')

    @model_validator(mode='after')
    def outcome_matches_type(self) -> 'DeviceEventRequest':
        if (self.type == 'result') != (self.outcome is not None):
            raise ValueError('result 事件必须带 outcome，其他事件不得带 outcome')
        return self


class DeviceConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    attempt: int = Field(ge=1, le=1000, strict=True)
    action: TaskAction


class DeviceConfirmationResponse(BaseModel):
    confirmation_id: UUID
    status: Literal['pending', 'approved', 'rejected', 'revoked', 'expired']


class EventAck(BaseModel):
    protocol_version: str
    task_id: UUID
    attempt: int
    seq: int
    status: str
    terminal: bool


class DispatchAction(BaseModel):
    kind: str
    params: dict[str, Any]


class DispatchMessage(BaseModel):
    type: str
    protocol_version: str
    task_id: UUID
    attempt: int
    device_seq: int
    action: DispatchAction
    confirm_level: str
    action_digest: str
    correlation_id: UUID
    submitted_at: datetime
    expires_at: datetime


class PendingList(BaseModel):
    items: list[DispatchMessage]


class HeartbeatResponse(BaseModel):
    protocol_version: str
    device_id: UUID
    server_time: datetime
