"""MCP stdio transport for private deployments (T-124, PRD 8.3#15)."""

import sqlalchemy as sa
from alembic import op

revision = "0099_mcp_stdio"
down_revision = "0098_custom_domains"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("mcp_connections", sa.Column("command", sa.String(length=500), nullable=False, server_default=""))
    op.add_column("mcp_connections", sa.Column("args", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("mcp_connections", "args")
    op.drop_column("mcp_connections", "command")
