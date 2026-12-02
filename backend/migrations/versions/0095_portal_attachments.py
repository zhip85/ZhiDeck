import sqlalchemy as sa
from alembic import op

revision = "0095_portal_attachments"
down_revision = "0094_portal_call_budget"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "portal_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("file_key", sa.String(length=300), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("scan_status", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["message_id", "tenant_id"],
            ["messages.id", "messages.tenant_id"],
            name="fk_portal_attachments_message_same_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("file_key"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_portal_attachments_id_tenant"),
    )
    op.create_index("ix_portal_attachments_tenant_id", "portal_attachments", ["tenant_id"])
    op.create_index(
        "ix_portal_attachments_owner_pending",
        "portal_attachments",
        ["tenant_id", "owner_user_id", "message_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_portal_attachments_owner_pending", table_name="portal_attachments")
    op.drop_index("ix_portal_attachments_tenant_id", table_name="portal_attachments")
    op.drop_table("portal_attachments")
