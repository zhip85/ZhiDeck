"""Results of the platform's own synthetic health probes (T-123); read by the availability views (T-103)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from beework.models import Base, utc_now


class HealthProbe(Base):
    __tablename__ = "health_probes"
    __table_args__ = (Index("ix_health_probes_check_time", "region", "name", "checked_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    region: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)  # postgres | valkey | gateway | tracing | knowledge
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # An error class name only — never an exception message, which could carry a URL, a host or a credential.
    detail: Mapped[str | None] = mapped_column(String(120))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
