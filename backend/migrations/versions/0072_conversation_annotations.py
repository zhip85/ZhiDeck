"""Session annotations (T-082)

Revision ID: 0072_conversation_annotations
Revises: 0071_china_region_compliance
Create Date: 2026-11-19 11:20:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0072_conversation_annotations"
down_revision: str | None = "0071_china_region_compliance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint("uq_messages_id_tenant", "messages", ["id", "tenant_id"])
    op.create_table(
        "conversation_annotations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(24), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("annotated_by", sa.Uuid(), nullable=True),
        sa.Column("annotated_by_name", sa.String(120), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id", "tenant_id"],
            ["conversations.id", "conversations.tenant_id"],
            ondelete="CASCADE",
            name="fk_annotation_conversation_same_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["message_id", "tenant_id"],
            ["messages.id", "messages.tenant_id"],
            ondelete="CASCADE",
            name="fk_annotation_message_same_tenant",
        ),
    )
    op.create_index("ix_conversation_annotations_tenant_id", "conversation_annotations", ["tenant_id"])
    op.create_index("ix_annotations_tenant_status", "conversation_annotations", ["tenant_id", "status"])
    op.create_index("ix_annotations_tenant_label", "conversation_annotations", ["tenant_id", "label"])
    op.create_index("ix_annotations_conversation", "conversation_annotations", ["conversation_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_annotations_conversation", table_name="conversation_annotations")
    op.drop_index("ix_annotations_tenant_label", table_name="conversation_annotations")
    op.drop_index("ix_annotations_tenant_status", table_name="conversation_annotations")
    op.drop_index("ix_conversation_annotations_tenant_id", table_name="conversation_annotations")
    op.drop_table("conversation_annotations")
    op.drop_constraint("uq_messages_id_tenant", "messages", type_="unique")
