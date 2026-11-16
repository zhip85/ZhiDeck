"""China region: Beijing replaces Shanghai, model filing (备案), platform AI-label settings (T-131)

Revision ID: 0071_china_region_compliance
Revises: 0070_password_reset_tokens
Create Date: 2026-11-16 14:00:00.000000
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0071_china_region_compliance'
down_revision: str | None = '0070_password_reset_tokens'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The first launch region is Beijing; the catalogue never had a Shanghai deployment, so this is a rename of the code.
    op.execute("UPDATE tenants SET region = 'cn_beijing' WHERE region = 'cn_shanghai'")
    op.execute("UPDATE platform_models SET region = 'cn_beijing' WHERE region = 'cn_shanghai'")
    op.add_column("platform_models", sa.Column("domestic_filed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("platform_models", sa.Column("filing_number", sa.String(80), nullable=True))
    op.create_table(
        "platform_ai_label_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("text_zh", sa.String(40), nullable=False),
        sa.Column("text_en", sa.String(80), nullable=False),
        sa.Column("position", sa.String(24), nullable=False),
        sa.Column("im_prefix", sa.String(80), nullable=False),
        sa.Column("updated_by", sa.String(120), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("messages", sa.Column("ai_generated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("messages", sa.Column("generator", sa.String(160), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "generator")
    op.drop_column("messages", "ai_generated")
    op.drop_table("platform_ai_label_settings")
    op.drop_column("platform_models", "filing_number")
    op.drop_column("platform_models", "domestic_filed")
    op.execute("UPDATE platform_models SET region = 'cn_shanghai' WHERE region = 'cn_beijing'")
    op.execute("UPDATE tenants SET region = 'cn_shanghai' WHERE region = 'cn_beijing'")
