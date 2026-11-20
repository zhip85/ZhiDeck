"""Add the standard tenant index to evaluations.

Revision ID: 0077_evaluation_tenant_index
Revises: 0076_evaluation_publish_gate
Create Date: 2026-11-20 14:40:00.000000
"""
from typing import Sequence

from alembic import op


revision: str = "0077_evaluation_tenant_index"
down_revision: str | None = "0076_evaluation_publish_gate"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_evaluations_tenant_id", "evaluations", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_evaluations_tenant_id", table_name="evaluations")
