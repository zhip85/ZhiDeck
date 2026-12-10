from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck.audit_maintenance import prune_expired_audit_events
from zhideck.compliance import get_policy
from zhideck.conversations import end_inactive_conversations, purge_expired_conversations
from zhideck.dashboard_stats import (
    local_day_bounds,
    prune_dashboard_history,
    rebuild_tenant_dashboard,
    refresh_daily_assistant_stats,
    refresh_tenant_dashboard,
)
from zhideck.login_security import release_expired_locks
from zhideck.models import Tenant
from zhideck.worker.queue import enqueue, job_handler, prune_finished_jobs


@job_handler("audit.retention")
def audit_retention(db: Session, _payload: dict) -> None:
    prune_expired_audit_events(db)


@job_handler("jobs.retention")
def jobs_retention(db: Session, _payload: dict) -> None:
    prune_finished_jobs(db)


@job_handler("conversations.end_inactive")
def conversations_end_inactive(db: Session, _payload: dict) -> None:
    end_inactive_conversations(db)


@job_handler("conversations.retention")
def conversations_retention(db: Session, _payload: dict) -> None:
    purge_expired_conversations(db)


@job_handler("traces.retention")
def traces_retention(db: Session, _payload: dict) -> None:
    from zhideck.traces import purge_expired_traces

    purge_expired_traces(db)


@job_handler("capabilities.mcp_health")
def capabilities_mcp_health(db: Session, payload: dict) -> None:
    from zhideck.capability_service import mcp_health_job

    mcp_health_job(db, payload)


@job_handler("channels.health")
def channels_health(db: Session, payload: dict) -> None:
    from zhideck.channel_health import channel_health_job

    channel_health_job(db, payload)


@job_handler("keys.expiry_notice")
def keys_expiry_notice(db: Session, payload: dict) -> None:
    from zhideck.api_keys import announce_expiring_keys

    announce_expiring_keys(db)


@job_handler("portal.reclaim_idle_seats")
def portal_reclaim_idle_seats(db: Session, _payload: dict) -> None:
    from zhideck.portal_seat_service import reclaim_idle_for_all_tenants

    reclaim_idle_for_all_tenants(db)


@job_handler("auth.release_locks")
def auth_release_locks(db: Session, _payload: dict) -> None:
    release_expired_locks(db)


@job_handler("dashboard.refresh")
def dashboard_refresh(db: Session, _payload: dict) -> None:
    for tenant in db.scalars(select(Tenant).where(Tenant.status != "deleted")).all():
        refresh_tenant_dashboard(db, tenant)


@job_handler("dashboard.refresh_day")
def dashboard_refresh_day(db: Session, payload: dict) -> None:
    tenant = db.get(Tenant, UUID(payload["tenant_id"]))
    if tenant is None or tenant.status == "deleted" or tenant.timezone != payload["timezone"]:
        return
    day = date.fromisoformat(payload["day"])
    cutoff = datetime.now(UTC) - timedelta(days=get_policy(db, tenant.id).retention_days)
    if local_day_bounds(day, tenant.timezone)[0] >= cutoff:
        refresh_daily_assistant_stats(db, tenant, day)


@job_handler("dashboard.rebuild")
def dashboard_rebuild(db: Session, payload: dict) -> None:
    if tenant_id := payload.get("tenant_id"):
        tenant = db.get(Tenant, UUID(tenant_id))
        if tenant is not None and tenant.status != "deleted":
            rebuild_tenant_dashboard(db, tenant)
        return
    for tenant in db.scalars(select(Tenant).where(Tenant.status != "deleted")).all():
        today = datetime.now(UTC).astimezone(ZoneInfo(tenant.timezone)).date()
        refresh_daily_assistant_stats(db, tenant, today - timedelta(days=1))


@job_handler("dashboard.retention")
def dashboard_retention(db: Session, _payload: dict) -> None:
    prune_dashboard_history(db)


def enqueue_scheduled_jobs(db: Session, *, now: datetime | None = None) -> None:
    current_time = now or datetime.now(UTC)
    window = current_time.date().isoformat()
    enqueue(db, "audit.retention", {}, idempotency_key=f"audit.retention:{window}")
    enqueue(db, "traces.retention", {}, idempotency_key=f"traces.retention:{window}")
    enqueue(db, "jobs.retention", {}, idempotency_key=f"jobs.retention:{window}")
    enqueue(db, "conversations.retention", {}, idempotency_key=f"conversations.retention:{window}")
    enqueue(db, "memory.retention", {}, idempotency_key=f"memory.retention:{window}")
    enqueue(db, "portal.reclaim_idle_seats", {}, idempotency_key=f"portal.reclaim_idle_seats:{window}")
    hour = f"{window}T{current_time.hour:02d}"
    enqueue(db, "tenants.auto_lifecycle", {}, idempotency_key=f"tenants.auto_lifecycle:{hour}")
    enqueue(db, "gateway.reconcile_access", {}, idempotency_key=f"gateway.reconcile_access:{hour}")
    enqueue(db, "knowledge.reconcile", {}, idempotency_key=f"knowledge.reconcile:{hour}")
    enqueue(db, "knowledge.expire_faqs", {}, idempotency_key=f"knowledge.expire_faqs:{hour}")
    five_minutes = f"{window}T{current_time.hour:02d}:{current_time.minute // 5 * 5:02d}"
    ten_minutes = f"{window}T{current_time.hour:02d}:{current_time.minute // 10 * 10:02d}"
    enqueue(db, "dashboard.refresh", {}, idempotency_key=f"dashboard.refresh:{ten_minutes}")
    enqueue(db, "dashboard.retention", {}, idempotency_key=f"dashboard.retention:{window}")
    enqueue(db, "dashboard.rebuild", {}, idempotency_key=f"dashboard.rebuild.daily:{window}")
    enqueue(db, "conversations.end_inactive", {}, idempotency_key=f"conversations.end_inactive:{five_minutes}")
    enqueue(db, "approvals.sweep", {}, idempotency_key=f"approvals.sweep:{five_minutes}")
    enqueue(db, "device_tasks.expire", {}, idempotency_key=f"device_tasks.expire:{five_minutes}")
    enqueue(db, "auth.release_locks", {}, idempotency_key=f"auth.release_locks:{five_minutes}")
    enqueue(db, "probe.run", {}, idempotency_key=f"probe.run:{five_minutes}")
    enqueue(db, "knowledge.sweep_documents", {}, idempotency_key=f"knowledge.sweep_documents:{five_minutes}")
    enqueue(db, "usage.sync", {}, idempotency_key=f"usage.sync:{five_minutes}")
    enqueue(db, "capabilities.mcp_health", {}, idempotency_key=f"capabilities.mcp_health:{five_minutes}")
    enqueue(db, "channels.health", {}, idempotency_key=f"channels.health:{five_minutes}")
    enqueue(db, "notifications.digest", {}, idempotency_key=f"notifications.digest:{hour}")
    enqueue(db, "keys.expiry_notice", {}, idempotency_key=f"keys.expiry_notice:{window}")
    enqueue(db, "usage.month_rollover", {}, idempotency_key=f"usage.month_rollover:{hour}")
