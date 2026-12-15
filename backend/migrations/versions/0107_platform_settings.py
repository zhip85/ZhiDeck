"""Store platform sidebar settings."""

import sqlalchemy as sa
from alembic import op

revision = "0107_platform_settings"
down_revision = "0106_app_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("sidebar_cards", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_platform_settings_singleton"),
    )
    op.execute("INSERT INTO platform_settings (id, sidebar_cards, row_version) VALUES (1, '{}', 1)")


def downgrade() -> None:
    op.drop_table("platform_settings")
