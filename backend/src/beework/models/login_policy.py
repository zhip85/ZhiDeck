from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import Base, utc_now
from beework.models.mixins import TenantOwnedMixin, VersionedMixin


class TenantLoginPolicy(Base, TenantOwnedMixin, VersionedMixin):
    """A tenant's sign-in rules (SET-032). A tenant without a row uses the defaults in ``login_policy.DEFAULTS``."""

    __tablename__ = "tenant_login_policies"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_tenant_login_policies_tenant"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    enforce_sso: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mfa_mode: Mapped[str] = mapped_column(String(8), nullable=False, default="off")  # off | admins | all
    password_min_length: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    password_complexity: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    password_max_age_days: Mapped[int | None] = mapped_column(Integer)  # None: never expires
    session_idle_minutes: Mapped[int | None] = mapped_column(Integer)  # None: the platform default
    ip_allowlist: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # CIDR blocks; empty: no restriction
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class UserMfa(Base):
    """A user's authenticator (one per account). ``enabled_at`` stays empty until the first code was confirmed."""

    __tablename__ = "user_mfa"

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_step: Mapped[int | None] = mapped_column(Integer)  # the newest 30-second step already accepted (replay guard)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MfaRecoveryCode(Base):
    __tablename__ = "mfa_recovery_codes"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class PasswordResetToken(Base):
    """A one-time link to choose a new password (emailed to the account's own address). Only a hash of the token is stored; a new request
    replaces older unused ones, and a link works once, within its lifetime."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False, default="self")  # self | admin:<user id>
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
