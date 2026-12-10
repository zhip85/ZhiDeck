from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKeyConstraint, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from zhideck.models import Base, utc_now
from zhideck.models.mixins import TenantOwnedMixin


class Evaluation(Base, TenantOwnedMixin):
    """An evaluation of one assistant version against a dataset (T-083, OPS-031..034, PRD 5.1).

    The dataset is resolved into ``items`` when the evaluation is created, so a later edit of the test cases or annotations
    never changes what was measured. ``results`` holds one entry per item; scores are percentages 0..100.
    """

    __tablename__ = "evaluations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assistant_id", "tenant_id"], ["assistants.id", "assistants.tenant_id"], ondelete="CASCADE",
            name="fk_evaluations_assistant_same_tenant",
        ),
        Index("ix_evaluations_tenant_created", "tenant_id", "created_at"),
        Index("ix_evaluations_assistant", "assistant_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    assistant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # same shape as a test run's target
    target_label: Mapped[str] = mapped_column(String(40), nullable=False, default="draft")
    dataset: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {source, case_type?, labels?}
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{input, expected, type}]
    metrics: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # accuracy | grounding | safety | latency
    threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=85)
    judge_model_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    route_model_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")  # queued/running/passed/failed/cancelled
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall: Mapped[float | None] = mapped_column(Float)
    scores: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    results: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    worker_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
