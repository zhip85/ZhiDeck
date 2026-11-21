"""Persist response-time aggregates.

Revision ID: 0081_dashboard_response_time
Revises: 0080_dashboard_backfill
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0081_dashboard_response_time"
down_revision: str | None = "0080_dashboard_backfill"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("daily_assistant_stats", sa.Column("response_count", sa.Integer(), nullable=True))
    op.add_column("daily_assistant_stats", sa.Column("response_total_ms", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("daily_assistant_stats", "response_total_ms")
    op.drop_column("daily_assistant_stats", "response_count")
