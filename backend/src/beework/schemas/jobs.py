from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


JobFailureCode = Literal["worker_timeout", "handler_missing", "attempt_failed", "attempts_exhausted", "job_stopped"]


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    tenant_id: UUID | None
    status: str
    attempts: int
    max_attempts: int
    run_after: datetime
    locked_at: datetime | None
    created_at: datetime
    finished_at: datetime | None
    failure_code: JobFailureCode | None
