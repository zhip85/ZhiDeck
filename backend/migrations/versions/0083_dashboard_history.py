"""Preserve dashboard history across organization deletion and rollback.

Revision ID: 0083_dashboard_history
Revises: 0082_dashboard_organization
"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0083_dashboard_history"
down_revision: str | None = "0082_dashboard_organization"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLLUPS = ("daily_assistant_stats", "daily_assistant_active_users")
_SNAPSHOTS = ("conversations", "runs", "usage_facts")
_ARCHIVES = (*tuple(f"dashboard_rollback_{table}" for table in (*_ROLLUPS, *_SNAPSHOTS)), "dashboard_rollback_metadata")
_FREEZE_FUNCTION = "dashboard_rollback_freeze"


def _lock_tables() -> None:
    op.execute(
        "LOCK TABLE conversations, runs, usage_facts, daily_assistant_stats, "
        "daily_assistant_active_users IN ACCESS EXCLUSIVE MODE"
    )


def upgrade() -> None:
    _lock_tables()
    for table in _ROLLUPS:
        op.drop_constraint(f"fk_{table}_organization_tenant", table, type_="foreignkey")
    for table in _SNAPSHOTS:
        op.drop_constraint(f"fk_{table}_dashboard_organization_id", table, type_="foreignkey")

    connection = op.get_bind()
    present = {table for table in _ARCHIVES if sa.inspect(connection).has_table(table)}
    if not present:
        return
    if present != set(_ARCHIVES):
        raise RuntimeError("Incomplete dashboard rollback archive; cannot restore attribution safely")

    for table in _ROLLUPS:
        op.execute(f"DROP TRIGGER IF EXISTS dashboard_rollback_freeze ON {table}")
    op.execute("DROP FUNCTION IF EXISTS dashboard_rollback_freeze()")
    for table in reversed(_ROLLUPS):
        op.execute(f"DELETE FROM {table}")
    for table in _ROLLUPS:
        op.execute(f"INSERT INTO {table} SELECT * FROM dashboard_rollback_{table}")
    usage_table_recreated = connection.scalar(sa.text(
        "SELECT usage_facts_oid <> 'usage_facts'::regclass::oid::bigint FROM dashboard_rollback_metadata"
    ))
    if usage_table_recreated:
        op.execute(
            "INSERT INTO usage_facts SELECT * FROM dashboard_rollback_usage_facts "
            "ON CONFLICT (request_id) DO NOTHING"
        )
    for table in _SNAPSHOTS:
        key = "request_id" if table == "usage_facts" else "id"
        op.execute(
            f"UPDATE {table} AS target SET dashboard_organization_id = archive.dashboard_organization_id "
            f"FROM dashboard_rollback_{table} AS archive WHERE target.{key} = archive.{key}"
        )
    for table in _ARCHIVES:
        op.drop_table(table)


def downgrade() -> None:
    _lock_tables()
    connection = op.get_bind()
    if any(sa.inspect(connection).has_table(table) for table in _ARCHIVES):
        raise RuntimeError("Dashboard rollback archive already exists; refusing to overwrite it")
    op.execute(
        "CREATE TABLE dashboard_rollback_metadata AS "
        "SELECT 'usage_facts'::regclass::oid::bigint AS usage_facts_oid"
    )
    for table in _ROLLUPS:
        op.execute(f"CREATE TABLE dashboard_rollback_{table} AS TABLE {table}")
    for table in _SNAPSHOTS:
        key = "request_id" if table == "usage_facts" else "id"
        columns = "*" if table == "usage_facts" else f"{key}, dashboard_organization_id"
        op.execute(f"CREATE TABLE dashboard_rollback_{table} AS SELECT {columns} FROM {table}")

    for table in _ROLLUPS:
        op.execute(
            f"DELETE FROM {table} AS row WHERE NOT row.organization_verified OR NOT EXISTS "
            "(SELECT 1 FROM organizations AS org WHERE org.id = row.organization_id "
            "AND org.tenant_id = row.tenant_id)"
        )
    for table in _SNAPSHOTS:
        op.execute(
            f"UPDATE {table} AS row SET dashboard_organization_id = NULL "
            "WHERE row.dashboard_organization_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM organizations AS org WHERE org.id = row.dashboard_organization_id "
            "AND org.tenant_id = row.tenant_id)"
        )
        op.create_foreign_key(
            f"fk_{table}_dashboard_organization_id", table, "organizations",
            ["dashboard_organization_id"], ["id"], ondelete="SET NULL",
        )
    for table in _ROLLUPS:
        op.create_foreign_key(
            f"fk_{table}_organization_tenant", table, "organizations",
            ["organization_id", "tenant_id"], ["id", "tenant_id"], ondelete="CASCADE",
        )
    op.execute(
        "CREATE FUNCTION dashboard_rollback_freeze() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Dashboard rollups are frozen during attribution rollback'; END; $$"
    )
    for table in _ROLLUPS:
        op.execute(
            f"CREATE TRIGGER dashboard_rollback_freeze BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION dashboard_rollback_freeze()"
        )
