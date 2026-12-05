"""Request and response models for the Workbench release registry (T-203/BC-01-E-MVP)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from beework.api.conventions import ApiError, validate_public_https_url
from beework.workbench_release import normalize_version


class ReleaseCreate(BaseModel):
    version: str = Field(min_length=1, max_length=32)
    download_url: str = Field(min_length=1, max_length=500)
    sha256: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")
    notes: str = Field(default="", max_length=500)

    @field_validator("version")
    @classmethod
    def valid_version(cls, value: str) -> str:
        return normalize_version(value)

    @field_validator("download_url")
    @classmethod
    def public_https_url(cls, value: str) -> str:
        try:
            return validate_public_https_url(value.strip())
        except ApiError as exc:
            raise ValueError(exc.detail) from None

    @field_validator("notes")
    @classmethod
    def strip_notes(cls, value: str) -> str:
        return value.strip()


class ReleaseResponse(BaseModel):
    id: str
    version: str
    download_url: str
    sha256: str
    notes: str
    created_at: datetime


class MinVersionWrite(BaseModel):
    min_version: str = Field(min_length=1, max_length=32)
    row_version: int = Field(ge=0)  # 0 while no minimum has ever been configured

    @field_validator("min_version")
    @classmethod
    def valid_version(cls, value: str) -> str:
        return normalize_version(value)


class MinVersionResponse(BaseModel):
    min_version: str | None
    row_version: int
    updated_by: str | None
    updated_at: datetime | None
    latest_version: str | None


class VersionCheckRequest(BaseModel):
    client_version: str = Field(min_length=1, max_length=32)
    device_ref: str = Field(default="", max_length=64)

    @field_validator("client_version")
    @classmethod
    def valid_version(cls, value: str) -> str:
        return normalize_version(value)


class VersionCheckResponse(BaseModel):
    decision: Literal["allow", "upgrade_required"]
    client_version: str
    min_version: str | None
    latest_version: str | None
    upgrade_url: str | None


class HandshakeResponse(BaseModel):
    id: str
    tenant_id: str
    user_id: str | None
    device_ref: str
    client_version: str
    min_version: str | None
    decision: str
    created_at: datetime
