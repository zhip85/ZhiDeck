"""Portal resource bindings, employee access and immutable publication records."""

import sqlalchemy as sa
from alembic import op

revision = "0093_portal_resources"
down_revision = "0092_merge_portal_retrieval"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "portal_resource_settings",
        sa.Column("scope", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), unique=True
        ),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("live_version_id", sa.Uuid()),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.create_table(
        "portal_resource_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "scope",
            sa.String(36),
            sa.ForeignKey("portal_resource_settings.scope", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope", "sequence", name="uq_portal_resource_seq"),
    )
    op.create_table(
        "portal_resource_access",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("entry_id", sa.Uuid(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("audience", sa.String(16), nullable=False),
        sa.Column("organization_ids", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
    )
    op.execute("""CREATE FUNCTION portal_resources_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Portal resource versions are immutable'; END $$""")
    op.execute(
        "CREATE TRIGGER portal_resources_immutable BEFORE UPDATE ON portal_resource_versions FOR EACH ROW EXECUTE FUNCTION portal_resources_immutable()"
    )


def downgrade():
    used = op.get_bind().scalar(
        sa.text(
            "SELECT count(*) FROM conversations WHERE jsonb_array_length(COALESCE(portal_agent_snapshot::jsonb->'resources'->'bindings', '[]'::jsonb)) > 0"
        )
    )
    if used:
        raise RuntimeError("已有门户资源会话，不可直接降级；请先制定数据与权限保全方案")
    op.execute("DROP TRIGGER portal_resources_immutable ON portal_resource_versions")
    op.execute("DROP FUNCTION portal_resources_immutable()")
    op.drop_table("portal_resource_access")
    op.drop_table("portal_resource_versions")
    op.drop_table("portal_resource_settings")
