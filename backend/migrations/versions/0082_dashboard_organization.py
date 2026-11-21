"""Track known organization attribution for dashboard facts.

Revision ID: 0082_dashboard_organization
Revises: 0081_dashboard_response_time
"""
from datetime import UTC, datetime
from typing import Sequence
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision: str = "0082_dashboard_organization"
down_revision: str | None = "0081_dashboard_response_time"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("conversations", "runs", "usage_facts"):
        op.add_column(table, sa.Column("dashboard_organization_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            f"fk_{table}_dashboard_organization_id", table, "organizations",
            ["dashboard_organization_id"], ["id"], ondelete="SET NULL",
        )
    for table in ("daily_assistant_stats", "daily_assistant_active_users"):
        op.add_column(table, sa.Column(
            "organization_verified", sa.Boolean(), nullable=False, server_default=sa.false(),
        ))
        op.alter_column(table, "organization_verified", server_default=None)
    op.drop_constraint("uq_daily_assistant_stats_key", "daily_assistant_stats", type_="unique")
    op.create_unique_constraint(
        "uq_daily_assistant_stats_key", "daily_assistant_stats",
        ["tenant_id", "environment", "day", "organization_id", "assistant_id", "organization_verified"],
    )
    op.drop_constraint("daily_assistant_active_users_pkey", "daily_assistant_active_users", type_="primary")
    op.create_primary_key(
        "daily_assistant_active_users_pkey", "daily_assistant_active_users",
        ["tenant_id", "environment", "day", "organization_id", "organization_verified", "assistant_id", "end_user_id"],
    )
    tenants = sa.table("tenants", sa.column("id", sa.Uuid()), sa.column("status", sa.String()))
    jobs = sa.table(
        "jobs", sa.column("id", sa.Uuid()), sa.column("kind", sa.String()), sa.column("payload", sa.JSON()),
        sa.column("tenant_id", sa.Uuid()), sa.column("status", sa.String()), sa.column("attempts", sa.Integer()),
        sa.column("max_attempts", sa.Integer()), sa.column("run_after", sa.DateTime(timezone=True)),
        sa.column("idempotency_key", sa.String()), sa.column("created_at", sa.DateTime(timezone=True)),
    )
    connection = op.get_bind()
    now = datetime.now(UTC)
    for tenant_id in connection.scalars(sa.select(tenants.c.id).where(tenants.c.status != "deleted")):
        connection.execute(jobs.insert().values(
            id=uuid4(), kind="dashboard.rebuild", payload={"tenant_id": str(tenant_id)}, tenant_id=tenant_id,
            status="queued", attempts=0, max_attempts=5, run_after=now,
            idempotency_key=f"dashboard.attribution:{tenant_id}", created_at=now,
        ))


def downgrade() -> None:
    connection = op.get_bind()
    for table in ("daily_assistant_stats", "daily_assistant_active_users"):
        columns = "tenant_id, environment, day, organization_id, assistant_id"
        if table == "daily_assistant_active_users":
            columns += ", end_user_id"
        duplicates = connection.scalar(sa.text(
            f"SELECT EXISTS (SELECT 1 FROM {table} GROUP BY {columns} HAVING count(*) > 1)"
        ))
        if duplicates:
            raise RuntimeError(
                "Cannot downgrade dashboard attribution while verified and unverified rows share a key; "
                "the old schema cannot preserve both."
            )
    jobs = sa.table("jobs", sa.column("status", sa.String()), sa.column("idempotency_key", sa.String()))
    op.execute(jobs.delete().where(
        jobs.c.status == "queued", jobs.c.idempotency_key.like("dashboard.attribution:%"),
    ))
    op.execute(jobs.update().where(
        jobs.c.idempotency_key.like("dashboard.attribution:%"),
    ).values(idempotency_key=None))
    op.drop_constraint("daily_assistant_active_users_pkey", "daily_assistant_active_users", type_="primary")
    op.create_primary_key(
        "daily_assistant_active_users_pkey", "daily_assistant_active_users",
        ["tenant_id", "environment", "day", "organization_id", "assistant_id", "end_user_id"],
    )
    op.drop_constraint("uq_daily_assistant_stats_key", "daily_assistant_stats", type_="unique")
    op.create_unique_constraint(
        "uq_daily_assistant_stats_key", "daily_assistant_stats",
        ["tenant_id", "environment", "day", "organization_id", "assistant_id"],
    )
    for table in ("daily_assistant_active_users", "daily_assistant_stats"):
        op.drop_column(table, "organization_verified")
    for table in ("usage_facts", "runs", "conversations"):
        op.drop_constraint(f"fk_{table}_dashboard_organization_id", table, type_="foreignkey")
        op.drop_column(table, "dashboard_organization_id")
