"""Preserve request-level run and capability attribution for trace costs.

Revision ID: 0087_trace_usage
Revises: 0086_tenant_profiles
"""
import sqlalchemy as sa
from alembic import op

revision = "0087_trace_usage"
down_revision = "0086_tenant_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("usage_facts", sa.Column("run_id", sa.Uuid(), nullable=True))
    op.add_column("usage_facts", sa.Column("tool_name", sa.String(200), nullable=True))
    op.add_column("usage_facts", sa.Column("tokens_in", sa.BigInteger(), nullable=True))
    op.add_column("usage_facts", sa.Column("tokens_out", sa.BigInteger(), nullable=True))
    op.create_index("ix_usage_facts_run_id", "usage_facts", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_usage_facts_run_id", table_name="usage_facts")
    for column in ("tokens_out", "tokens_in", "tool_name", "run_id"):
        op.drop_column("usage_facts", column)
