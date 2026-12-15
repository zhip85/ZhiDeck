"""Preserve ToA bindings on pause and record marketplace lifecycle state."""

import sqlalchemy as sa
from alembic import op

revision = "0108_app_marketplace"
down_revision = "0106_app_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("registered_apps", sa.Column("release_version", sa.String(64)))
    with op.batch_alter_table("app_mounts") as batch:
        batch.add_column(sa.Column("uninstalled_at", sa.DateTime(timezone=True)))
        batch.drop_constraint("ck_app_mounts_binding", type_="check")
        batch.create_check_constraint(
            "ck_app_mounts_binding", "(institution_id IS NULL AND bearer_encrypted IS NULL) OR "
            "(institution_id IS NOT NULL AND bearer_encrypted IS NOT NULL)",
        )
        batch.create_check_constraint(
            "ck_app_mounts_uninstalled", "uninstalled_at IS NULL OR (NOT enabled AND institution_id IS NULL)",
        )


def downgrade() -> None:
    # The old schema cannot store a paused binding.
    op.execute("UPDATE app_mounts SET institution_id = NULL, bearer_encrypted = NULL WHERE NOT enabled")
    op.execute("DELETE FROM app_mounts WHERE uninstalled_at IS NOT NULL")
    with op.batch_alter_table("app_mounts") as batch:
        batch.drop_constraint("ck_app_mounts_uninstalled", type_="check")
        batch.drop_constraint("ck_app_mounts_binding", type_="check")
        batch.create_check_constraint(
            "ck_app_mounts_binding", "(institution_id IS NULL AND bearer_encrypted IS NULL) OR "
            "(enabled AND institution_id IS NOT NULL AND bearer_encrypted IS NOT NULL)",
        )
        batch.drop_column("uninstalled_at")
    op.drop_column("registered_apps", "release_version")
