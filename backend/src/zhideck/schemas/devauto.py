from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

TaskState = Literal["queued", "running", "done"]
Lane = Literal["primary", "secondary"]


class QueueStatus(BaseModel):
    lane: Lane
    queued: int = Field(ge=0)
    running: int = Field(ge=0)
    done: int = Field(ge=0)


class DispatchTask(BaseModel):
    reference: str = Field(pattern=r"^\d{1,12}-\d{1,12}$")
    lane: Lane
    status: TaskState
    updated_at: datetime


class ConfirmationStatus(BaseModel):
    id: str = Field(pattern=r"^c\d{1,12}$")
    status: Literal["pending", "approved", "rejected", "executed", "executed_blocked"]


class DevAutoOverview(BaseModel):
    observed_at: datetime
    queues: list[QueueStatus] = Field(min_length=2, max_length=2)
    tasks: list[DispatchTask] = Field(max_length=40)
    confirmations: list[ConfirmationStatus] | None = Field(max_length=40)
    confirmation_pending: int | None = Field(ge=0)
    stale_running: int = Field(ge=0)


class DevAutoSnapshot(DevAutoOverview):
    tenant_id: UUID
