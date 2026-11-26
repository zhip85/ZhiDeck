"""Per-knowledge-base retrieval settings (T-180); existing rows keep the behaviour they had."""

import sqlalchemy as sa
from alembic import op

revision = "0090_kb_retrieval_settings"
down_revision = "0089_merge_t100_trace"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("knowledge_bases", sa.Column("retrieval_method", sa.String(16), nullable=False, server_default="semantic"))
    op.add_column("knowledge_bases", sa.Column("hybrid_vector_weight", sa.Numeric(3, 2), nullable=False, server_default="0.70"))
    op.add_column("knowledge_bases", sa.Column("faq_threshold", sa.Numeric(3, 2), nullable=True))
    op.add_column("knowledge_bases", sa.Column("faq_margin", sa.Numeric(3, 2), nullable=False, server_default="0.05"))


def downgrade():
    op.drop_column("knowledge_bases", "faq_margin")
    op.drop_column("knowledge_bases", "faq_threshold")
    op.drop_column("knowledge_bases", "hybrid_vector_weight")
    op.drop_column("knowledge_bases", "retrieval_method")
