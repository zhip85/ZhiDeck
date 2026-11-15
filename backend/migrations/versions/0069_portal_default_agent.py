"""The portal's default agent: answers when an employee asks without choosing an app

Revision ID: 0069_portal_default_agent
Revises: 0068_assistant_categories
Create Date: 2026-11-16 12:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0069_portal_default_agent'
down_revision: str | None = '0068_assistant_categories'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("portal_settings") as batch:
        batch.add_column(sa.Column("default_assistant_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_portal_settings_default_assistant", "assistants", ["default_assistant_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("portal_settings") as batch:
        batch.drop_constraint("fk_portal_settings_default_assistant", type_="foreignkey")
        batch.drop_column("default_assistant_id")
