from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ProfileWrite(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class MfaSetup(BaseModel):
    secret: str
    uri: str  # otpauth:// link; the page draws it as a QR code


class MfaCode(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class MfaDisable(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=16)


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]  # shown once; only hashes are kept


class PasswordRules(BaseModel):
    min_length: int
    complexity: bool
    max_age_days: int | None


class SecurityState(BaseModel):
    mfa_enabled: bool
    mfa_pending_setup: bool  # a secret was created but no code confirmed yet
    mfa_required: bool  # some tenant of this person asks for it
    recovery_codes_left: int
    password_changed_at: datetime | None
    password_expires_at: datetime | None
    password_rules: PasswordRules
    restriction: Literal["mfa_enroll", "password_expired"] | None


class LoginPolicyWrite(BaseModel):
    enforce_sso: bool = False
    mfa_mode: Literal["off", "admins", "all"] = "off"
    password_min_length: int = Field(default=8, ge=8, le=64)
    password_complexity: bool = False
    password_max_age_days: int | None = Field(default=None, ge=30, le=365)
    session_idle_minutes: int | None = Field(default=None, ge=15, le=10080)
    ip_allowlist: list[str] = Field(default_factory=list, max_length=50)
    row_version: int | None = None


class LoginPolicyResponse(LoginPolicyWrite):
    row_version: int
    your_ip: str | None
    lockout_max_failures: int
    lockout_minutes: int
    sso_available: bool
    updated_at: datetime | None


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordResetSent(BaseModel):
    sent: bool
