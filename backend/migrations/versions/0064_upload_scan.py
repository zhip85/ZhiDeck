"""Malware scan status on uploaded knowledge files and skill packages (T-121)

Revision ID: 0064_upload_scan
Revises: 0063_conversation_quality
Create Date: 2026-11-15 18:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0064_upload_scan'
down_revision: str | None = '0063_conversation_quality'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("knowledge_documents", "skills"):
        op.add_column(table, sa.Column("scan_status", sa.String(10), nullable=False, server_default="skipped"))
        op.add_column(table, sa.Column("scan_signature", sa.String(100), nullable=True))


def downgrade() -> None:
    for table in ("knowledge_documents", "skills"):
        op.drop_column(table, "scan_signature")
        op.drop_column(table, "scan_status")
