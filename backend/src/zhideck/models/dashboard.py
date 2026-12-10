from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base, utc_now


class DailyAssistantStat(Base):
    __tablename__ = "daily_assistant_stats"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "environment", "day", "organization_id", "assistant_id", "organization_verified",
            name="uq_daily_assistant_stats_key",
        ),
        ForeignKeyConstraint(
            ["assistant_id", "tenant_id"],
            ["assistants.id", "assistants.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_stats_assistant_tenant",
        ),
        Index("ix_daily_assistant_stats_tenant_day", "tenant_id", "day", "environment"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    environment: Mapped[str] = mapped_column(String(16), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    organization_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    organization_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    assistant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ended: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    handoff: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    abandoned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    points: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal(0))
    average_first_token_ms: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    first_token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_token_total_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    response_count: Mapped[int | None] = mapped_column(Integer)
    response_total_ms: Mapped[int | None] = mapped_column(BigInteger)
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class DailyAssistantActiveUser(Base):
    __tablename__ = "daily_assistant_active_users"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assistant_id", "tenant_id"],
            ["assistants.id", "assistants.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_active_users_assistant_tenant",
        ),
        ForeignKeyConstraint(
            ["end_user_id", "tenant_id"],
            ["end_users.id", "end_users.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_active_users_end_user_tenant",
        ),
        Index("ix_daily_assistant_active_users_tenant_day", "tenant_id", "environment", "day"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    environment: Mapped[str] = mapped_column(String(16), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    organization_verified: Mapped[bool] = mapped_column(Boolean, primary_key=True, default=True)
    assistant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    end_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
