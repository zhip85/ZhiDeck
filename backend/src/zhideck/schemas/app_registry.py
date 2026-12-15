from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

APP_KEY_PATTERN = r'^[a-z][a-z0-9-]{2,39}$'
CHANNEL_ID_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$'


ReleaseVersion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class AppCreateRequest(BaseModel):
    app_key: str = Field(pattern=APP_KEY_PATTERN)
    name: str
    description: str | None = Field(default=None, max_length=500)
    release_version: ReleaseVersion | None = None


class AppUpdateRequest(BaseModel):
    name: str
    description: str | None = Field(default=None, max_length=500)
    release_version: ReleaseVersion | None = None
    row_version: int


class AppOfflineRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class AppResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    app_key: str
    name: str
    description: str
    release_version: str | None
    status: str
    row_version: int
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime
    offlined_at: datetime | None
    offlined_by: UUID | None


class CredentialIssueRequest(BaseModel):
    tenant_id: UUID
    channel_id: str = Field(pattern=CHANNEL_ID_PATTERN)
    name: str | None = Field(default=None, max_length=80)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class CredentialRotateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')  # a grace period is not supported: the old credential is refused at once (PLAN 3.5)

    expires_in_days: int | None = Field(default=None, ge=1, le=3650)  # for the new credential; none = no expiry


class CredentialRevokeRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class CredentialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    app_id: UUID
    tenant_id: UUID
    channel_id: str
    name: str
    masked: str
    status: str
    expires_at: datetime | None
    created_by: UUID | None
    created_at: datetime
    last_used_at: datetime | None
    superseded_at: datetime | None
    rotated_from_id: UUID | None
    revoked_at: datetime | None
    revoked_by: UUID | None
    revoke_reason: str | None


class CredentialIssueResponse(CredentialResponse):
    credential: str  # plaintext, returned exactly once


class AppCallVerifyResponse(BaseModel):
    app_id: UUID
    tenant_id: UUID
    channel_id: str
    credential_id: UUID
