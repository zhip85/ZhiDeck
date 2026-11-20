"""Evaluations (T-083)

Revision ID: 0075_evaluations
Revises: 0074_capability_approval_mode
Create Date: 2026-11-20 13:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0075_evaluations"
down_revision: str | None = "0074_capability_approval_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("target", sa.JSON(), nullable=False),
        sa.Column("target_label", sa.String(length=40), nullable=False),
        sa.Column("dataset", sa.JSON(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.Column("judge_model_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Integer(), nullable=False),
        sa.Column("overall", sa.Float(), nullable=True),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("worker_token", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assistant_id", "tenant_id"], ["assistants.id", "assistants.tenant_id"], ondelete="CASCADE",
            name="fk_evaluations_assistant_same_tenant",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evaluations_tenant_created", "evaluations", ["tenant_id", "created_at"])
    op.create_index("ix_evaluations_assistant", "evaluations", ["assistant_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_evaluations_assistant", table_name="evaluations")
    op.drop_index("ix_evaluations_tenant_created", table_name="evaluations")
    op.drop_table("evaluations")
