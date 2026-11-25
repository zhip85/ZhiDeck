"""Persist billing and security contact duties."""
import sqlalchemy as sa
from alembic import op

revision = "0087_tenant_contacts"
down_revision = "0086_tenant_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("tenant_contacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("duty", sa.String(16), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("invitation_id", sa.Uuid(), sa.ForeignKey("member_invitations.id", ondelete="SET NULL")),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("tenant_id", "email", "duty", name="uq_tenant_contact_email_duty"))
    op.create_index("ix_tenant_contacts_tenant_id", "tenant_contacts", ["tenant_id"])


def downgrade():
    op.drop_table("tenant_contacts")
