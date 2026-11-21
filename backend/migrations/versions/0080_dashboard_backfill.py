"""Schedule initial dashboard rollups for existing tenants.

Revision ID: 0080_dashboard_backfill
Revises: 0079_dashboard_metrics
"""
from datetime import UTC, datetime
from typing import Sequence
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision: str = "0080_dashboard_backfill"
down_revision: str | None = "0079_dashboard_metrics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()), sa.column("status", sa.String()))
    jobs = sa.table(
        "jobs",
        sa.column("id", sa.Uuid()),
        sa.column("kind", sa.String()),
        sa.column("payload", sa.JSON()),
        sa.column("tenant_id", sa.Uuid()),
        sa.column("status", sa.String()),
        sa.column("attempts", sa.Integer()),
        sa.column("max_attempts", sa.Integer()),
        sa.column("run_after", sa.DateTime(timezone=True)),
        sa.column("idempotency_key", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    connection = op.get_bind()
    now = datetime.now(UTC)
    tenant_ids = connection.scalars(sa.select(tenants.c.id).where(tenants.c.status != "deleted"))
    for tenant_id in tenant_ids:
        connection.execute(
            jobs.insert().values(
                id=uuid4(),
                kind="dashboard.rebuild",
                payload={"tenant_id": str(tenant_id)},
                tenant_id=tenant_id,
                status="queued",
                attempts=0,
                max_attempts=5,
                run_after=now,
                idempotency_key=f"dashboard.initial:{tenant_id}",
                created_at=now,
            )
        )


def downgrade() -> None:
    jobs = sa.table("jobs", sa.column("status", sa.String()), sa.column("idempotency_key", sa.String()))
    op.execute(
        jobs.delete().where(
            jobs.c.status == "queued",
            jobs.c.idempotency_key.like("dashboard.initial:%"),
        )
    )
    op.execute(
        jobs.update().where(jobs.c.idempotency_key.like("dashboard.initial:%")).values(idempotency_key=None)
    )
