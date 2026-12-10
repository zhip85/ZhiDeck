from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class PlatformAuditEvent(BaseModel):
    id: UUID
    action: str
    category: str
    result: str
    created_at: datetime
    actor_user_id: UUID | None


class PlatformAuditEvents(BaseModel):
    events: list[PlatformAuditEvent]
    total: int
    limit: int
    offset: int
