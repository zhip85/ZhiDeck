"""Per-capability human approval of agent tool calls (T-181)

Revision ID: 0074_capability_approval_mode
Revises: 0073_annotation_asset_links
Create Date: 2026-11-20 11:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0074_capability_approval_mode"
down_revision: str | None = "0073_annotation_asset_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("capability_entries", sa.Column("approval_mode", sa.String(length=8), nullable=False, server_default="none"))


def downgrade() -> None:
    op.drop_column("capability_entries", "approval_mode")
