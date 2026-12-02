"""A run paused on the end user's write confirmation (T-164)."""

import sqlalchemy as sa
from alembic import op

revision = "0097_run_confirmation"
down_revision = "0096_merge_skill_attachments"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("runs", sa.Column("pending_confirmation", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("runs", "pending_confirmation")
