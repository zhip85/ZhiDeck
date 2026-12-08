from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, field_validator

from beework.workbench_release import normalize_version


class DeviceIssueRequest(BaseModel):
    name: str
    user_id: UUID
    csr_pem: str = Field(min_length=1, max_length=8192)  # PKCS#10; the device keeps its private key
    validity_days: int = Field(default=365, ge=1, le=825)


class DeviceRevokeRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    user_id: UUID
    name: str
    serial: str
    fingerprint: str
    status: str
    not_before: datetime
    not_after: datetime
    issued_by: UUID | None
    created_at: datetime
    revoked_at: datetime | None
    revoked_by: UUID | None
    revoke_reason: str | None
    last_handshake_at: datetime | None
    disabled_reported_at: datetime | None


class DeviceIssueResponse(DeviceResponse):
    certificate_pem: str
    ca_certificate_pem: str


class DeviceHandshakeRequest(BaseModel):
    client_version: str = Field(min_length=1, max_length=32)

    @field_validator("client_version")
    @classmethod
    def valid_version(cls, value: str) -> str:
        return normalize_version(value)


class DeviceDisabledReport(BaseModel):
    device_id: UUID
    disabled_at: AwareDatetime


class DeviceHandshakeResponse(BaseModel):
    decision: Literal["allow"] = "allow"
    device_id: UUID
    tenant_id: UUID
    user_id: UUID
    name: str
    not_after: datetime
    channel_token: str  # for the task channel (Authorization: Bearer); a new handshake replaces the previous one


class DeviceLicenseUpdate(BaseModel):
    device_limit: int = Field(ge=0, le=1_000_000)
    row_version: int | None = None  # required to be current when the licence row already exists and a value is sent


class DeviceLicenseResponse(BaseModel):
    device_limit: int
    active: int
    remaining: int
    row_version: int  # 0 = no licence row yet


class DeviceLoginRequest(BaseModel):
    """Sign-in on the device domain (059 A01). ``tenant_id`` is needed when the user belongs to several workspaces."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    mfa_code: str | None = Field(default=None, max_length=16)
    tenant_id: UUID | None = None


class DeviceLoginResponse(BaseModel):
    login_ticket: str
    expires_in: int
    tenant_id: UUID
    user_id: UUID
