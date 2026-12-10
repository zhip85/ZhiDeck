"""Published portal resource bindings and separately revocable employee access."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base, utc_now


class PortalResourceSettings(Base):
    __tablename__ = "portal_resource_settings"
    scope: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), unique=True
    )
    draft: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    live_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class PortalResourceVersion(Base):
    __tablename__ = "portal_resource_versions"
    __table_args__ = (UniqueConstraint("scope", "sequence", name="uq_portal_resource_seq"),)
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scope: Mapped[str] = mapped_column(
        String(36), ForeignKey("portal_resource_settings.scope", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    actor_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class PortalResourceAccess(Base):
    __tablename__ = "portal_resource_access"
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    entry_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    audience: Mapped[str] = mapped_column(String(16), nullable=False, default="orgs")
    organization_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class PortalResourceBudget(Base):
    __tablename__ = "portal_resource_budgets"
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


@event.listens_for(PortalResourceVersion, "before_update")
def immutable_version(_mapper, _connection, _target):
    raise ValueError("Portal resource versions are immutable")
