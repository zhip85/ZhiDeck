"""Add tenant console mounts and ToA bindings."""

import sqlalchemy as sa
from alembic import op

revision = "0106_app_management"
down_revision = "0105_workbench_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_mounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("app_id", sa.Uuid(), sa.ForeignKey("registered_apps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("institution_id", sa.String(120)),
        sa.Column("bearer_encrypted", sa.Text()),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("app_id", "tenant_id", name="uq_app_mounts_app_tenant"),
        sa.UniqueConstraint("app_id", "institution_id", name="uq_app_mounts_app_institution"),
        sa.CheckConstraint(
            "(institution_id IS NULL AND bearer_encrypted IS NULL) OR "
            "(enabled AND institution_id IS NOT NULL AND bearer_encrypted IS NOT NULL)",
            name="ck_app_mounts_binding",
        ),
    )
    op.create_index("ix_app_mounts_tenant_id", "app_mounts", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("app_mounts")
