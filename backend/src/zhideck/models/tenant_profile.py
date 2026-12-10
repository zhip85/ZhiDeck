"""Contract identity and explicit primary-administrator ownership (T-100)."""
from datetime import date
from uuid import UUID

from sqlalchemy import Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base


class TenantProfile(Base):
    __tablename__ = "tenant_profiles"

    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    opening: Mapped[str] = mapped_column(String(16), nullable=False, default="legacy")
    company_size: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    admin_phone: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    customer_success_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    contract_start: Mapped[date | None] = mapped_column(Date)
    contract_end: Mapped[date | None] = mapped_column(Date)
    primary_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    primary_invitation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("member_invitations.id", ondelete="SET NULL"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str | None] = mapped_column(String(64))
