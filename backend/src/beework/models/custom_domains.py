"""White-label custom domains bound to a tenant (T-124, PRD 3.14.1)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import Base
from beework.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin


class TenantCustomDomain(Base, TenantOwnedMixin, TimestampMixin, VersionedMixin):
    """The custom host name a tenant's console / portal answers on.

    A tenant has at most one. ``status`` is ``pending`` until DNS points the name at this deployment and the tenant (or
    the platform) verifies it; only then does the ingress ``ask`` endpoint allow on-demand TLS for the name.
    """

    __tablename__ = "tenant_custom_domains"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_tenant_custom_domains_tenant"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    domain: Mapped[str] = mapped_column(String(253), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    verification_token: Mapped[str] = mapped_column(String(64), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    certificate_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
