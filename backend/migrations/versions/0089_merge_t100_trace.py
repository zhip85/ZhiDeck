"""Merge tenant provisioning and trace usage migration heads."""

revision = "0089_merge_t100_trace"
down_revision = ("0088_tenant_admin_phone", "0087_trace_usage")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
