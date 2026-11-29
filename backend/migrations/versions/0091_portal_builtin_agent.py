"""Portal Agent drafts and published configurations."""
import sqlalchemy as sa
from alembic import op

revision = "0091_portal_builtin_agent"
down_revision = "0089_merge_t100_trace"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("portal_agent_settings",
        sa.Column("scope", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), unique=True),
        sa.Column("legacy_mode", sa.Boolean(), nullable=False),
        sa.Column("assistant_id", sa.Uuid(), sa.ForeignKey("assistants.id", ondelete="RESTRICT")),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("live_version_id", sa.Uuid()))
    # Remember legacy intent independently of a nullable assistant FK: deleting the
    # selected assistant must not silently turn the tenant into builtin mode.
    op.execute("""INSERT INTO portal_agent_settings (scope, tenant_id, legacy_mode, draft, row_version)
        SELECT CAST(tenant_id AS text), tenant_id, true, '{}'::json, 0 FROM portal_settings
        WHERE default_assistant_id IS NOT NULL""")
    op.create_table("portal_agent_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope", sa.String(36), sa.ForeignKey("portal_agent_settings.scope", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope", "sequence", name="uq_portal_agent_version_seq"))

    op.add_column("conversations", sa.Column("portal_agent_snapshot", sa.JSON()))
    op.execute("""CREATE FUNCTION beework_guard_portal_agent_version_update() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'portal Agent versions are immutable'; END; $$ LANGUAGE plpgsql""")
    op.execute("""CREATE TRIGGER trg_portal_agent_versions_immutable BEFORE UPDATE ON portal_agent_versions
        FOR EACH ROW EXECUTE FUNCTION beework_guard_portal_agent_version_update()""")


def downgrade():
    connection = op.get_bind()
    if (connection.scalar(sa.text("SELECT count(*) FROM conversations WHERE portal_agent_snapshot IS NOT NULL"))
            or connection.scalar(sa.text("SELECT count(*) FROM portal_agent_settings WHERE assistant_id IS NOT NULL"))):
        raise RuntimeError("内置 Agent 会话仍存在，请先导出并制定保全方案，不可直接降级")
    op.drop_column("conversations", "portal_agent_snapshot")
    op.execute("DROP TRIGGER trg_portal_agent_versions_immutable ON portal_agent_versions")
    op.execute("DROP FUNCTION beework_guard_portal_agent_version_update()")
    op.drop_table("portal_agent_versions")
    op.drop_table("portal_agent_settings")
