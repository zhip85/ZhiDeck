"""Asset links generated from conversation annotations (T-082)

Revision ID: 0073_annotation_asset_links
Revises: 0072_conversation_annotations
Create Date: 2026-11-19 14:20:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0073_annotation_asset_links"
down_revision: str | None = "0072_conversation_annotations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversation_annotations", sa.Column("generated_faq_id", sa.Uuid(), nullable=True))
    op.add_column("conversation_annotations", sa.Column("generated_test_case_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversation_annotations", "generated_test_case_id")
    op.drop_column("conversation_annotations", "generated_faq_id")
