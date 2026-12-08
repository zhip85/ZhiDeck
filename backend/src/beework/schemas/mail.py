"""Platform-facing mail delivery records (T-008). Recipients only ever leave as masks."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MailDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    job_id: UUID | None
    template: str
    locale: str
    recipient_masked: str
    status: str
    error: str | None
    attempts: int
    sent_at: datetime | None
    created_at: datetime


    @field_validator("error")
    @classmethod
    def safe_error(cls, value: str | None) -> str | None:
        if value is None or value in {"recipient_refused", "smtp_auth_failed", "smtp_unreachable", "invalid_message"}:
            return value
        return "delivery_failed"


class MailSettingsResponse(BaseModel):
    """The mail server in force. The password is never returned, only whether one is stored."""

    source: str  # database | environment
    transport: str
    host: str
    port: int
    username: str
    has_password: bool
    use_tls: bool
    use_ssl: bool
    mail_from: str
    updated_at: datetime | None = None
    updated_by_name: str | None = None


class MailSettingsWrite(BaseModel):
    transport: str = Field(pattern="^(smtp|console)$")
    host: str = Field(default="", max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str = Field(default="", max_length=255)
    password: str | None = Field(default=None, max_length=500, description="Omit to keep the stored password")
    clear_password: bool = False
    use_tls: bool = True
    use_ssl: bool = False
    mail_from: str = Field(max_length=320)


class MailTestRequest(BaseModel):
    to: str | None = Field(default=None, max_length=320, description="Defaults to the signed-in administrator's address")
    settings: MailSettingsWrite | None = Field(default=None, description="Try these values without saving them")


class MailTestResponse(BaseModel):
    ok: bool
    error: str | None = None
    recipient_masked: str
