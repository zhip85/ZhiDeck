"""Portal builtin Agent drafts and immutable publication history (T-183)."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base, utc_now


class PortalAgentSettings(Base):
    __tablename__ = "portal_agent_settings"

    scope: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), unique=True)
    legacy_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    assistant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("assistants.id", ondelete="RESTRICT"))
    draft: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    live_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))


class PortalAgentVersion(Base):
    __tablename__ = "portal_agent_versions"
    __table_args__ = (UniqueConstraint("scope", "sequence", name="uq_portal_agent_version_seq"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scope: Mapped[str] = mapped_column(String(36), ForeignKey("portal_agent_settings.scope", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


@event.listens_for(PortalAgentVersion, "before_update")
def immutable_version(_mapper, _connection, _target):
    raise ValueError("Portal Agent published versions are immutable")
