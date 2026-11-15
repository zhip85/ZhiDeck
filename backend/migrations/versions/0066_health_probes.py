"""Synthetic health probe results (T-123)

Revision ID: 0066_health_probes
Revises: 0065_data_keys
Create Date: 2026-11-15 21:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0066_health_probes'
down_revision: str | None = '0065_data_keys'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "health_probes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("region", sa.String(40), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("detail", sa.String(120), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_health_probes_check_time", "health_probes", ["region", "name", "checked_at"])


def downgrade() -> None:
    op.drop_index("ix_health_probes_check_time", table_name="health_probes")
    op.drop_table("health_probes")
