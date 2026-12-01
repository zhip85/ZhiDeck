"""Step-type Skills: the declared workflow and whether it writes."""

import sqlalchemy as sa
from alembic import op

revision = "0095_skill_workflow"
down_revision = "0094_portal_call_budget"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("skills", sa.Column("workflow", sa.JSON(), nullable=True))
    op.add_column(
        "skills",
        sa.Column("workflow_writes", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("tool_invocations", sa.Column("skill_id", sa.Uuid(), nullable=True))
    op.add_column("tool_invocations", sa.Column("step_id", sa.String(length=64), nullable=True))


def downgrade():
    op.drop_column("tool_invocations", "step_id")
    op.drop_column("tool_invocations", "skill_id")
    op.drop_column("skills", "workflow_writes")
    op.drop_column("skills", "workflow")
