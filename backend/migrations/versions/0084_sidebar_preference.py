"""Persist the user's sidebar preference.

Revision ID: 0084_sidebar_preference
Revises: 0083_dashboard_history
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0084_sidebar_preference"
down_revision: str | None = "0083_dashboard_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("sidebar_collapsed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("users", "sidebar_collapsed")
