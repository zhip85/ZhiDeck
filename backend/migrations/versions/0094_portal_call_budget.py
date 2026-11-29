"""Shared logical tool-call budget across portal root and delegated tools."""

import sqlalchemy as sa
from alembic import op

revision = "0094_portal_call_budget"
down_revision = "0093_portal_resources"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "portal_resource_budgets",
        sa.Column(
            "run_id", sa.Uuid(), sa.ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("calls", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("portal_resource_budgets")
