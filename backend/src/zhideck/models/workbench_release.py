"""Workbench release registry, minimum-version policy and handshake records (T-203/BC-01-E-MVP)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base, utc_now
from zhideck.models.mixins import TenantOwnedMixin, VersionedMixin


class WorkbenchRelease(Base):
    """A registered Workbench build. Platform-wide (no tenant); rows are never edited or deleted."""

    __tablename__ = "workbench_releases"
    __table_args__ = (UniqueConstraint("version", name="uq_workbench_releases_version"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    download_url: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WorkbenchVersionPolicy(VersionedMixin, Base):
    """Singleton row (scope ``global``) holding the minimum allowed client version; absent = no gate."""

    __tablename__ = "workbench_version_policy"

    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    min_version: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WorkbenchHandshake(TenantOwnedMixin, Base):
    """One version check made at a client handshake. Metadata only, append-only."""

    __tablename__ = "workbench_handshakes"
    __table_args__ = (Index("ix_workbench_handshakes_created_at", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Opaque until BC-01-A issues device certificates; then it carries the certificate's device id.
    device_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    client_version: Mapped[str] = mapped_column(String(32), nullable=False)
    min_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
