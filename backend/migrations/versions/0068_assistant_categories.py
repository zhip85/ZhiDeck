"""Assistant categories describe a purpose: the old "insurance" (an industry) becomes customer service

Revision ID: 0068_assistant_categories
Revises: 0067_mail_settings
Create Date: 2026-11-16 09:00:00.000000
"""
from typing import Sequence

from alembic import op


revision: str = '0068_assistant_categories'
down_revision: str | None = '0067_mail_settings'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE assistants SET category = 'customer_service' WHERE category = 'insurance'")


def downgrade() -> None:
    # The old value cannot be told apart from genuine customer service afterwards, so nothing is reverted.
    pass
