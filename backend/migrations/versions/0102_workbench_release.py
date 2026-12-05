"""Workbench release registry, minimum version policy and handshake records (T-203/BC-01-E-MVP)."""

import sqlalchemy as sa
from alembic import op

revision = "0102_workbench_release"
down_revision = "0101_cross_end_session"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workbench_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("download_url", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version", name="uq_workbench_releases_version"),
    )
    op.create_table(
        "workbench_version_policy",
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("min_version", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("scope"),
    )
    op.create_table(
        "workbench_handshakes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("device_ref", sa.String(length=64), nullable=False),
        sa.Column("client_version", sa.String(length=32), nullable=False),
        sa.Column("min_version", sa.String(length=32), nullable=True),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_workbench_handshakes_tenant_id", "workbench_handshakes", ["tenant_id"])
    op.create_index("ix_workbench_handshakes_user_id", "workbench_handshakes", ["user_id"])
    op.create_index("ix_workbench_handshakes_created_at", "workbench_handshakes", ["created_at"])


def downgrade():
    op.drop_index("ix_workbench_handshakes_created_at", table_name="workbench_handshakes")
    op.drop_index("ix_workbench_handshakes_user_id", table_name="workbench_handshakes")
    op.drop_index("ix_workbench_handshakes_tenant_id", table_name="workbench_handshakes")
    op.drop_table("workbench_handshakes")
    op.drop_table("workbench_version_policy")
    op.drop_table("workbench_releases")
