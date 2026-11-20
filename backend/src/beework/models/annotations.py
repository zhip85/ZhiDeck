from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from beework.models import Base
from beework.models.mixins import TenantOwnedMixin, TimestampMixin, VersionedMixin


class ConversationAnnotation(Base, TenantOwnedMixin, TimestampMixin, VersionedMixin):
    __tablename__ = "conversation_annotations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "tenant_id"],
            ["conversations.id", "conversations.tenant_id"],
            ondelete="CASCADE",
            name="fk_annotation_conversation_same_tenant",
        ),
        ForeignKeyConstraint(
            ["message_id", "tenant_id"],
            ["messages.id", "messages.tenant_id"],
            ondelete="CASCADE",
            name="fk_annotation_message_same_tenant",
        ),
        Index("ix_annotations_tenant_status", "tenant_id", "status"),
        Index("ix_annotations_tenant_label", "tenant_id", "label"),
        Index("ix_annotations_conversation", "conversation_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assistant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    label: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    annotated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    annotated_by_name: Mapped[str | None] = mapped_column(String(120))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    generated_faq_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    generated_test_case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
