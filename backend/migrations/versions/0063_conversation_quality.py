"""Quality score breakdown on conversations (T-080)

Revision ID: 0063_conversation_quality
Revises: 0062_login_policy_mfa
Create Date: 2026-11-15 14:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0063_conversation_quality'
down_revision: str | None = '0062_login_policy_mfa'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("quality_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "quality_detail")
