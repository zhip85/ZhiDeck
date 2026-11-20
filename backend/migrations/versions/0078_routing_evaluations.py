"""Add expected routes and route evaluation policy.

Revision ID: 0078_routing_evaluations
Revises: 0077_evaluation_tenant_index
Create Date: 2026-11-20 15:10:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0078_routing_evaluations"
down_revision: str | None = "0077_evaluation_tenant_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assistant_test_cases", sa.Column("expected_route", sa.String(length=64), nullable=True))
    op.add_column("evaluations", sa.Column("route_model_id", sa.Uuid(), nullable=True))
    op.add_column(
        "tenant_compliance_policies",
        sa.Column("require_route_evaluation_pass", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "tenant_compliance_policies",
        sa.Column("route_accuracy_threshold", sa.Integer(), nullable=False, server_default="95"),
    )


def downgrade() -> None:
    op.drop_column("tenant_compliance_policies", "route_accuracy_threshold")
    op.drop_column("tenant_compliance_policies", "require_route_evaluation_pass")
    op.drop_column("evaluations", "route_model_id")
    op.drop_column("assistant_test_cases", "expected_route")
