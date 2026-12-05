"""Cross-device task protocol: devices, tasks and device-reported events (T-188/SV-01)."""

import sqlalchemy as sa
from alembic import op

revision = "0100_device_tasks"
down_revision = "0099_mcp_stdio"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workbench_devices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("next_seq", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_workbench_devices_id_tenant"),
        sa.UniqueConstraint("token_hash", name="uq_workbench_devices_token_hash"),
    )
    op.create_index("ix_workbench_devices_tenant_id", "workbench_devices", ["tenant_id"])
    op.create_index("ix_workbench_devices_tenant_user", "workbench_devices", ["tenant_id", "user_id"])

    op.create_table(
        "device_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("device_seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("state_machine_version", sa.String(length=8), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("confirm_level", sa.String(length=2), nullable=False),
        sa.Column("action_digest", sa.String(length=64), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("terminal_digest", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["workbench_devices.id", "workbench_devices.tenant_id"],
            name="fk_device_tasks_device_same_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_device_tasks_id_tenant"),
        sa.UniqueConstraint("tenant_id", "user_id", "idempotency_key", name="uq_device_tasks_idempotency"),
    )
    op.create_index("ix_device_tasks_tenant_id", "device_tasks", ["tenant_id"])
    op.create_index("ix_device_tasks_device_seq", "device_tasks", ["device_id", "device_seq"])
    op.create_index("ix_device_tasks_status_expires", "device_tasks", ["status", "expires_at"])
    op.create_index("ix_device_tasks_user_created", "device_tasks", ["tenant_id", "user_id", "created_at"])

    op.create_table(
        "device_task_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=24), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("terminal", sa.Boolean(), nullable=False),
        sa.Column("ack", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["task_id", "tenant_id"],
            ["device_tasks.id", "device_tasks.tenant_id"],
            name="fk_device_task_events_task_same_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "attempt", "seq", name="uq_device_task_events_key"),
    )
    op.create_index("ix_device_task_events_tenant_id", "device_task_events", ["tenant_id"])
    op.create_index(
        "uq_device_task_events_terminal",
        "device_task_events",
        ["task_id", "attempt"],
        unique=True,
        postgresql_where=sa.text("terminal"),
        sqlite_where=sa.text("terminal"),
    )


def downgrade():
    op.drop_index("uq_device_task_events_terminal", table_name="device_task_events")
    op.drop_index("ix_device_task_events_tenant_id", table_name="device_task_events")
    op.drop_table("device_task_events")
    op.drop_index("ix_device_tasks_user_created", table_name="device_tasks")
    op.drop_index("ix_device_tasks_status_expires", table_name="device_tasks")
    op.drop_index("ix_device_tasks_device_seq", table_name="device_tasks")
    op.drop_index("ix_device_tasks_tenant_id", table_name="device_tasks")
    op.drop_table("device_tasks")
    op.drop_index("ix_workbench_devices_tenant_user", table_name="workbench_devices")
    op.drop_index("ix_workbench_devices_tenant_id", table_name="workbench_devices")
    op.drop_table("workbench_devices")
