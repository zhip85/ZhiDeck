"""White-label custom domain requests / responses (T-124)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CustomDomainWriteRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    row_version: int | None = None


class CustomDomainResponse(BaseModel):
    domain: str
    status: Literal["pending", "active"]
    verification_token: str
    dns_record_name: str
    dns_target: str
    verified_at: datetime | None = None
    certificate_expires_at: datetime | None = None
    row_version: int
