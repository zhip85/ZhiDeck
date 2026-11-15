"""Envelope-encryption data keys (T-120)

Revision ID: 0065_data_keys
Revises: 0064_upload_scan
Create Date: 2026-11-15 20:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0065_data_keys'
down_revision: str | None = '0064_upload_scan'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("wrapped_dek", sa.Text(), nullable=False),
        sa.Column("key_ref", sa.String(120), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("scope", "version", name="uq_data_keys_scope_version"),
    )
    # At most one active key per scope (a partial unique index; PostgreSQL and SQLite both support it).
    op.create_index(
        "uq_data_keys_one_active", "data_keys", ["scope"], unique=True,
        postgresql_where=sa.text("status = 'active'"), sqlite_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    # The wrapped data keys live only in this table; dropping it would make every bw1.* secret unreadable.
    if op.get_bind().execute(sa.text("SELECT 1 FROM data_keys LIMIT 1")).first() is not None:
        raise RuntimeError(
            "data_keys is not empty: secrets are encrypted under these keys. "
            "Re-encrypt them to the legacy format first, or restore from backup instead of downgrading."
        )
    op.drop_index("uq_data_keys_one_active", table_name="data_keys")
    op.drop_table("data_keys")
