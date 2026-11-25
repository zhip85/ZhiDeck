"""Store the primary administrator contact phone."""
import sqlalchemy as sa
from alembic import op

revision = "0088_tenant_admin_phone"
down_revision = "0087_tenant_contacts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tenant_profiles", sa.Column("admin_phone", sa.String(40), nullable=False, server_default=""))
    op.alter_column("tenant_profiles", "admin_phone", server_default=None)


def downgrade():
    op.drop_column("tenant_profiles", "admin_phone")
