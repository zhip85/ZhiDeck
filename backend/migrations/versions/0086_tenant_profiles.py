"""Persist tenant identities and primary administrators; preserve existing tenant ownership.

Revision ID: 0086_tenant_profiles
Revises: 0085_merge_t009_t100
"""
import sqlalchemy as sa
from alembic import op

revision = "0086_tenant_profiles"
down_revision = "0085_merge_t009_t100"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_profiles",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("code", sa.String(80), unique=True, nullable=False),
        sa.Column("opening", sa.String(16), nullable=False),
        sa.Column("company_size", sa.String(24), nullable=False),
        sa.Column("country", sa.String(80), nullable=False),
        sa.Column("customer_success_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("contract_start", sa.Date()),
        sa.Column("contract_end", sa.Date()),
        sa.Column("primary_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("primary_invitation_id", sa.Uuid(), sa.ForeignKey("member_invitations.id", ondelete="SET NULL")),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(64)),
    )
    op.execute("""
        INSERT INTO tenant_profiles (tenant_id, code, opening, company_size, country, row_version, primary_user_id, primary_invitation_id)
        SELECT t.id, upper(t.slug), 'legacy', '', '', 1,
            (SELECT m.user_id FROM memberships m JOIN users u ON u.id = m.user_id
             WHERE m.tenant_id = t.id AND m.role = 'tenant_admin'
             ORDER BY CASE WHEN m.status = 'active' AND u.is_active THEN 0 ELSE 1 END, m.created_at, m.id LIMIT 1),
            (SELECT i.id FROM member_invitations i WHERE i.tenant_id = t.id AND i.role = 'tenant_admin'
             AND i.status IN ('pending', 'expired') ORDER BY i.created_at, i.id LIMIT 1)
        FROM tenants t
    """)
    op.execute("UPDATE tenant_profiles SET primary_invitation_id = NULL WHERE primary_user_id IS NOT NULL")
    op.execute("""
        UPDATE tenant_profiles SET opening = p.config->>'provisioning'
        FROM tenant_provisionings p
        WHERE p.tenant_id = tenant_profiles.tenant_id
          AND p.config->>'provisioning' IN ('formal', 'trial')
    """)


def downgrade() -> None:
    op.drop_table("tenant_profiles")
