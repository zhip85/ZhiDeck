"""Merge the resident platform-settings and marketplace revisions."""

revision = "0109_marketplace_resident"
down_revision = ("0107_platform_settings", "0108_app_marketplace")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
