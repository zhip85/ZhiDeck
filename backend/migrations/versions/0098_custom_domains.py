"""White-label custom domains bound to a tenant (T-124)."""

import sqlalchemy as sa
from alembic import op

revision = "0098_custom_domains"
down_revision = "0097_run_confirmation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tenant_custom_domains",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("verification_token", sa.String(length=64), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("certificate_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("domain"),
        sa.UniqueConstraint("tenant_id", name="uq_tenant_custom_domains_tenant"),
    )
    op.create_index("ix_tenant_custom_domains_tenant_id", "tenant_custom_domains", ["tenant_id"])


def downgrade():
    op.drop_index("ix_tenant_custom_domains_tenant_id", table_name="tenant_custom_domains")
    op.drop_table("tenant_custom_domains")
