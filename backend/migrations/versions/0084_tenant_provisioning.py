"""Durable tenant provisioning checkpoints.

Revision ID: 0084_tenant_provisioning
Revises: 0083_dashboard_history
"""
from alembic import op
import sqlalchemy as sa

revision = "0084_tenant_provisioning"
down_revision = "0083_dashboard_history"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tenant_provisionings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("requested_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("completed", sa.JSON(), nullable=False),
        sa.Column("failed_step", sa.String(32)),
        sa.Column("error", sa.String(240)),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("tenant_provisionings")
