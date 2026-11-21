"""Add tenant-local dashboard metrics.

Revision ID: 0079_dashboard_metrics
Revises: 0078_routing_evaluations
Create Date: 2026-11-21 00:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0079_dashboard_metrics"
down_revision: str | None = "0078_routing_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
    )
    op.add_column("runs", sa.Column("first_token_ms", sa.Integer(), nullable=True))
    op.create_table(
        "usage_facts",
        sa.Column("request_id", sa.String(length=160), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), nullable=False),
        sa.Column("environment", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("points", sa.Numeric(18, 4), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assistant_id", "tenant_id"],
            ["assistants.id", "assistants.tenant_id"],
            ondelete="CASCADE",
            name="fk_usage_facts_assistant_tenant",
        ),
        sa.PrimaryKeyConstraint("request_id"),
    )
    op.create_index(
        "ix_usage_facts_tenant_env_started", "usage_facts", ["tenant_id", "environment", "started_at"]
    )
    op.create_index("ix_usage_facts_assistant_started", "usage_facts", ["assistant_id", "started_at"])
    op.create_table(
        "daily_assistant_stats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("environment", sa.String(length=16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), nullable=False),
        sa.Column("conversations", sa.Integer(), nullable=False),
        sa.Column("ended", sa.Integer(), nullable=False),
        sa.Column("resolved", sa.Integer(), nullable=False),
        sa.Column("handoff", sa.Integer(), nullable=False),
        sa.Column("abandoned", sa.Integer(), nullable=False),
        sa.Column("active_users", sa.Integer(), nullable=False),
        sa.Column("points", sa.Numeric(18, 4), nullable=False),
        sa.Column("average_first_token_ms", sa.Numeric(12, 2), nullable=True),
        sa.Column("first_token_count", sa.Integer(), nullable=False),
        sa.Column("first_token_total_ms", sa.BigInteger(), nullable=False),
        sa.Column("call_count", sa.Integer(), nullable=False),
        sa.Column("success_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assistant_id", "tenant_id"],
            ["assistants.id", "assistants.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_stats_assistant_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "tenant_id"],
            ["organizations.id", "organizations.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_stats_organization_tenant",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "environment", "day", "organization_id", "assistant_id",
            name="uq_daily_assistant_stats_key",
        ),
    )
    op.create_index(
        "ix_daily_assistant_stats_tenant_day", "daily_assistant_stats", ["tenant_id", "day", "environment"]
    )
    op.create_table(
        "daily_assistant_active_users",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("environment", sa.String(length=16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), nullable=False),
        sa.Column("end_user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assistant_id", "tenant_id"],
            ["assistants.id", "assistants.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_active_users_assistant_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "tenant_id"],
            ["organizations.id", "organizations.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_active_users_organization_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["end_user_id", "tenant_id"],
            ["end_users.id", "end_users.tenant_id"],
            ondelete="CASCADE",
            name="fk_daily_assistant_active_users_end_user_tenant",
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "environment", "day", "organization_id", "assistant_id", "end_user_id"
        ),
    )
    op.create_index(
        "ix_daily_assistant_active_users_tenant_day",
        "daily_assistant_active_users",
        ["tenant_id", "environment", "day"],
    )


def downgrade() -> None:
    op.drop_index("ix_daily_assistant_active_users_tenant_day", table_name="daily_assistant_active_users")
    op.drop_table("daily_assistant_active_users")
    op.drop_index("ix_daily_assistant_stats_tenant_day", table_name="daily_assistant_stats")
    op.drop_table("daily_assistant_stats")
    op.drop_index("ix_usage_facts_assistant_started", table_name="usage_facts")
    op.drop_index("ix_usage_facts_tenant_env_started", table_name="usage_facts")
    op.drop_table("usage_facts")
    op.drop_column("runs", "first_token_ms")
    op.drop_column("tenants", "timezone")
