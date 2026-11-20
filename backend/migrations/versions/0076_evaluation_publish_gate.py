"""Tenant setting requiring passing regression tests before publish approval (T-083)

Revision ID: 0076_evaluation_publish_gate
Revises: 0075_evaluations
Create Date: 2026-11-20 14:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0076_evaluation_publish_gate"
down_revision: str | None = "0075_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenant_compliance_policies", sa.Column("require_evaluation_pass", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenant_compliance_policies", "require_evaluation_pass")
