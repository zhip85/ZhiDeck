"""Tenant-local daily rollups for the dashboard and agent performance reports."""

import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, select, text
from sqlalchemy.orm import Session

from zhideck.compliance import get_policy
from zhideck.models import Tenant
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation
from zhideck.models.dashboard import DailyAssistantActiveUser, DailyAssistantStat
from zhideck.models.runtime import Run
from zhideck.models.usage import UsageFact, UsageRecord
from zhideck.worker.queue import enqueue

logger = logging.getLogger(__name__)
ENVIRONMENTS = ("development", "staging", "production")
EXCLUDED_SOURCES = ("debug", "test", "eval")
TERMINAL_RUNS = ("succeeded", "failed", "cancelled")
ENDED_CONVERSATIONS = ("resolved", "handoff", "abandoned")
FACT_RETENTION_DAYS = 730


def local_day_bounds(day: date, timezone: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
    return start, end


def _lock_day(db: Session, tenant_id, day: date) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"dashboard-stats:{tenant_id}:{day.isoformat()}"},
        )


def _historical_conversation_day(conversation: Conversation, tenant: Tenant, now: datetime) -> date | None:
    if conversation.source in EXCLUDED_SOURCES or conversation.deleted_at is not None:
        return None
    started = conversation.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    zone = ZoneInfo(tenant.timezone)
    day = started.astimezone(zone).date()
    today = now.astimezone(zone).date()
    if day >= today - timedelta(days=1) or day < today - timedelta(days=FACT_RETENTION_DAYS):
        return None
    return day


def lock_historical_conversation_days(db: Session, conversations: Sequence[Conversation]) -> None:
    now = datetime.now(UTC)
    tenants = {tenant.id: tenant for tenant in db.scalars(
        select(Tenant).where(Tenant.id.in_({conversation.tenant_id for conversation in conversations}))
    )}
    days = {
        (conversation.tenant_id, day)
        for conversation in conversations
        if (tenant := tenants.get(conversation.tenant_id)) is not None
        if (day := _historical_conversation_day(conversation, tenant, now)) is not None
    }
    for tenant_id, day in sorted(days, key=lambda item: (str(item[0]), item[1])):
        _lock_day(db, tenant_id, day)


def update_historical_conversation_status(db: Session, conversation: Conversation, status: str) -> None:
    previous = conversation.status
    if previous == status:
        return
    tenant = db.get(Tenant, conversation.tenant_id)
    if tenant is None:
        return
    now = datetime.now(UTC)
    day = _historical_conversation_day(conversation, tenant, now)
    if day is None:
        return
    _lock_day(db, tenant.id, day)
    statement = select(DailyAssistantStat).where(
        DailyAssistantStat.tenant_id == tenant.id,
        DailyAssistantStat.assistant_id == conversation.assistant_id,
        DailyAssistantStat.environment == conversation.environment,
        DailyAssistantStat.day == day,
        DailyAssistantStat.organization_verified == (conversation.dashboard_organization_id is not None),
    )
    if conversation.dashboard_organization_id is not None:
        statement = statement.where(DailyAssistantStat.organization_id == conversation.dashboard_organization_id)
    stat = db.execute(statement).scalar_one_or_none()
    can_rebuild = local_day_bounds(day, tenant.timezone)[0] >= now - timedelta(
        days=get_policy(db, tenant.id).retention_days
    )
    if stat is not None and (previous not in ENDED_CONVERSATIONS or (
        stat.ended > 0 and getattr(stat, previous) > 0
    )):
        if previous in ENDED_CONVERSATIONS:
            stat.ended -= 1
            setattr(stat, previous, getattr(stat, previous) - 1)
        if status in ENDED_CONVERSATIONS:
            stat.ended += 1
            setattr(stat, status, getattr(stat, status) + 1)
    elif not can_rebuild:
        logger.error("Cannot reconcile historical dashboard status for conversation %s", conversation.id)
    if can_rebuild:
        enqueue(db, "dashboard.refresh_day", {
            "tenant_id": str(tenant.id), "day": day.isoformat(), "timezone": tenant.timezone,
        }, tenant_id=tenant.id)


def apply_dashboard_usage_facts(db: Session, facts: Sequence[UsageFact], *, now: datetime) -> None:
    if not facts:
        return
    tenant_ids = {fact.tenant_id for fact in facts}
    assistant_ids = {fact.assistant_id for fact in facts}
    tenants = {tenant.id: tenant for tenant in db.scalars(select(Tenant).where(Tenant.id.in_(tenant_ids)))}
    assistants = {assistant.id: assistant for assistant in db.scalars(
        select(Assistant).where(Assistant.id.in_(assistant_ids), Assistant.deleted_at.is_(None))
    )}
    amounts: dict[tuple[UUID, date, str, UUID, UUID | None], Decimal] = defaultdict(Decimal)
    for fact in facts:
        tenant = tenants.get(fact.tenant_id)
        assistant = assistants.get(fact.assistant_id)
        if tenant is None or assistant is None or fact.source in EXCLUDED_SOURCES:
            continue
        zone = ZoneInfo(tenant.timezone)
        started = fact.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        day = started.astimezone(zone).date()
        if day < now.astimezone(zone).date() - timedelta(days=FACT_RETENTION_DAYS):
            continue
        amounts[(fact.tenant_id, day, fact.environment, fact.assistant_id, fact.dashboard_organization_id)] += fact.points
    days = {(tenant_id, day) for tenant_id, day, _, _, _ in amounts}
    for tenant_id, day in sorted(days, key=lambda item: (str(item[0]), item[1])):
        _lock_day(db, tenant_id, day)
    for (tenant_id, day, environment, assistant_id, organization_id), amount in amounts.items():
        statement = select(DailyAssistantStat).where(
            DailyAssistantStat.tenant_id == tenant_id,
            DailyAssistantStat.day == day,
            DailyAssistantStat.environment == environment,
            DailyAssistantStat.assistant_id == assistant_id,
            DailyAssistantStat.organization_verified == (organization_id is not None),
        )
        if organization_id is not None:
            statement = statement.where(DailyAssistantStat.organization_id == organization_id)
        stat = db.scalar(statement.order_by(DailyAssistantStat.organization_id).limit(1))
        if stat is None:
            stat = DailyAssistantStat(
                tenant_id=tenant_id, day=day, environment=environment, assistant_id=assistant_id,
                organization_id=organization_id or assistants[assistant_id].organization_id,
                organization_verified=organization_id is not None,
                points=Decimal(0),
            )
            db.add(stat)
            db.flush()
        stat.points += amount
    for tenant_id, day in sorted(days, key=lambda item: (str(item[0]), item[1])):
        tenant = tenants[tenant_id]
        today = now.astimezone(ZoneInfo(tenant.timezone)).date()
        if day < today - timedelta(days=1) and local_day_bounds(day, tenant.timezone)[0] >= now - timedelta(
            days=get_policy(db, tenant_id).retention_days
        ):
            enqueue(db, "dashboard.refresh_day", {
                "tenant_id": str(tenant_id), "day": day.isoformat(), "timezone": tenant.timezone,
            }, tenant_id=tenant_id)


def refresh_daily_assistant_stats(db: Session, tenant: Tenant, day: date) -> None:
    start, end = local_day_bounds(day, tenant.timezone)
    _lock_day(db, tenant.id, day)

    assistants = db.execute(
        select(Assistant.id, Assistant.organization_id).where(
            Assistant.tenant_id == tenant.id,
            Assistant.deleted_at.is_(None),
        )
    ).all()
    assistant_organizations = {assistant_id: organization_id for assistant_id, organization_id in assistants}
    assistant_ids = list(assistant_organizations)
    db.execute(
        delete(DailyAssistantStat).where(
            DailyAssistantStat.tenant_id == tenant.id,
            DailyAssistantStat.day == day,
        )
    )
    db.execute(
        delete(DailyAssistantActiveUser).where(
            DailyAssistantActiveUser.tenant_id == tenant.id,
            DailyAssistantActiveUser.day == day,
        )
    )
    if not assistant_ids:
        db.commit()
        return

    metrics: dict[tuple[str, object, object, bool], dict[str, int | Decimal]] = {}

    def row_for(environment: str, assistant_id, organization_id) -> dict[str, int | Decimal]:
        verified = organization_id is not None
        organization_id = organization_id or assistant_organizations[assistant_id]
        return metrics.setdefault(
            (environment, assistant_id, organization_id, verified),
            {
                "conversations": 0, "ended": 0, "resolved": 0, "handoff": 0, "abandoned": 0,
                "active_users": 0, "points": Decimal(0), "call_count": 0, "success_count": 0,
                "first_token_count": 0, "first_token_total_ms": 0, "response_count": 0, "response_total_ms": 0,
            },
        )

    for assistant_id, environment, organization_id, status, count in db.execute(
        select(
            Conversation.assistant_id, Conversation.environment, Conversation.dashboard_organization_id,
            Conversation.status, func.count(),
        )
        .join(Assistant, Assistant.id == Conversation.assistant_id)
        .where(
            Conversation.tenant_id == tenant.id,
            Conversation.assistant_id.in_(assistant_ids),
            Conversation.started_at >= start,
            Conversation.started_at < end,
            Conversation.deleted_at.is_(None),
            Conversation.source.not_in(EXCLUDED_SOURCES),
        )
        .group_by(
            Conversation.assistant_id, Conversation.environment, Conversation.dashboard_organization_id,
            Conversation.status,
        )
    ):
        row = row_for(environment, assistant_id, organization_id)
        row["conversations"] += count
        if status in ENDED_CONVERSATIONS:
            row["ended"] += count
            row[status] += count

    active_user_rows = list(db.execute(
        select(
            Conversation.assistant_id,
            Conversation.environment,
            Conversation.dashboard_organization_id,
            Conversation.end_user_id,
        )
        .join(Assistant, Assistant.id == Conversation.assistant_id)
        .where(
            Conversation.tenant_id == tenant.id,
            Conversation.assistant_id.in_(assistant_ids),
            Conversation.started_at >= start,
            Conversation.started_at < end,
            Conversation.deleted_at.is_(None),
            Conversation.end_user_id.is_not(None),
            Conversation.source.not_in(EXCLUDED_SOURCES),
        )
        .distinct()
    ))
    active_users = [
        DailyAssistantActiveUser(
            tenant_id=tenant.id,
            environment=environment,
            day=day,
            organization_id=organization_id or assistant_organizations[assistant_id],
            organization_verified=organization_id is not None,
            assistant_id=assistant_id,
            end_user_id=end_user_id,
        )
        for assistant_id, environment, organization_id, end_user_id in active_user_rows
    ]
    active_counts: dict[tuple[str, object, object], int] = {}
    for assistant_id, environment, organization_id, _ in active_user_rows:
        key = (environment, assistant_id, organization_id)
        active_counts[key] = active_counts.get(key, 0) + 1
    for (environment, assistant_id, organization_id), count in active_counts.items():
        row_for(environment, assistant_id, organization_id)["active_users"] = count

    successful = case((Run.status == "succeeded", 1), else_=0)
    for assistant_id, environment, organization_id, calls, successes, first_count, first_total, response_count, response_total in db.execute(
        select(
            Run.assistant_id,
            Run.environment,
            Run.dashboard_organization_id,
            func.count(Run.id),
            func.sum(successful),
            func.count(Run.first_token_ms),
            func.coalesce(func.sum(Run.first_token_ms), 0),
            func.count(Run.latency_ms),
            func.coalesce(func.sum(Run.latency_ms), 0),
        )
        .where(
            Run.tenant_id == tenant.id,
            Run.assistant_id.in_(assistant_ids),
            Run.started_at >= start,
            Run.started_at < end,
            Run.status.in_(TERMINAL_RUNS),
            Run.source.not_in(EXCLUDED_SOURCES),
        )
        .group_by(Run.assistant_id, Run.environment, Run.dashboard_organization_id)
    ):
        row = row_for(environment, assistant_id, organization_id)
        row["call_count"] = calls
        row["success_count"] = successes
        row["first_token_count"] = first_count
        row["first_token_total_ms"] = first_total
        row["response_count"] = response_count
        row["response_total_ms"] = response_total

    for assistant_id, environment, organization_id, points, _requests in db.execute(
        select(
            UsageFact.assistant_id,
            UsageFact.environment,
            UsageFact.dashboard_organization_id,
            func.coalesce(func.sum(UsageFact.points), 0),
            func.count(UsageFact.request_id),
        )
        .where(
            UsageFact.tenant_id == tenant.id,
            UsageFact.assistant_id.in_(assistant_ids),
            UsageFact.started_at >= start,
            UsageFact.started_at < end,
            UsageFact.source.not_in(EXCLUDED_SOURCES),
        )
        .group_by(UsageFact.assistant_id, UsageFact.environment, UsageFact.dashboard_organization_id)
    ):
        row_for(environment, assistant_id, organization_id)["points"] = Decimal(points)

    utc_start = datetime.combine(day, time.min, tzinfo=UTC)
    utc_end = utc_start + timedelta(days=1)
    exact_utc_points = {
        (assistant_id, environment): Decimal(points)
        for assistant_id, environment, points in db.execute(
            select(UsageFact.assistant_id, UsageFact.environment, func.sum(UsageFact.points))
            .where(
                UsageFact.tenant_id == tenant.id,
                UsageFact.assistant_id.in_(assistant_ids),
                UsageFact.started_at >= utc_start,
                UsageFact.started_at < utc_end,
                UsageFact.source.not_in(EXCLUDED_SOURCES),
            )
            .group_by(UsageFact.assistant_id, UsageFact.environment)
        )
    }
    for assistant_id, environment, points in db.execute(
        select(
            UsageRecord.assistant_id,
            UsageRecord.environment,
            func.coalesce(func.sum(UsageRecord.points), 0),
        )
        .where(
            UsageRecord.tenant_id == tenant.id,
            UsageRecord.day == day,
            UsageRecord.assistant_id.in_(assistant_ids),
            UsageRecord.source.not_in(EXCLUDED_SOURCES),
        )
        .group_by(UsageRecord.assistant_id, UsageRecord.environment)
    ):
        legacy_points = Decimal(points) - exact_utc_points.get((assistant_id, environment), Decimal(0))
        if legacy_points:
            row_for(environment, assistant_id, None)["points"] += legacy_points

    now = datetime.now(UTC)
    records = []
    present = {(environment, assistant_id) for environment, assistant_id, _, _ in metrics}
    for assistant_id, organization_id in assistants:
        for environment in ENVIRONMENTS:
            if (environment, assistant_id) not in present:
                row_for(environment, assistant_id, organization_id)
    for (environment, assistant_id, organization_id, verified), row in metrics.items():
        first_count = int(row["first_token_count"])
        first_total = int(row["first_token_total_ms"])
        average = Decimal(first_total) / first_count if first_count else None
        records.append(
            DailyAssistantStat(
                tenant_id=tenant.id,
                environment=environment,
                day=day,
                organization_id=organization_id,
                organization_verified=verified,
                assistant_id=assistant_id,
                conversations=int(row["conversations"]),
                ended=int(row["ended"]),
                resolved=int(row["resolved"]),
                handoff=int(row["handoff"]),
                abandoned=int(row["abandoned"]),
                active_users=int(row["active_users"]),
                points=Decimal(row["points"]),
                average_first_token_ms=average,
                first_token_count=first_count,
                first_token_total_ms=first_total,
                response_count=int(row["response_count"]),
                response_total_ms=int(row["response_total_ms"]),
                call_count=int(row["call_count"]),
                success_count=int(row["success_count"]),
                updated_at=now,
            )
        )
    db.add_all(records)
    db.add_all(active_users)
    db.commit()


def refresh_tenant_dashboard(db: Session, tenant: Tenant, *, now: datetime | None = None) -> None:
    current = now or datetime.now(UTC)
    today = current.astimezone(ZoneInfo(tenant.timezone)).date()
    refresh_daily_assistant_stats(db, tenant, today)
    refresh_daily_assistant_stats(db, tenant, today - timedelta(days=1))


def rebuild_tenant_dashboard(db: Session, tenant: Tenant, *, now: datetime | None = None) -> None:
    current = now or datetime.now(UTC)
    today = current.astimezone(ZoneInfo(tenant.timezone)).date()
    cutoff = current - timedelta(days=get_policy(db, tenant.id).retention_days)
    existing_days = set(db.scalars(
        select(DailyAssistantStat.day).where(
            DailyAssistantStat.tenant_id == tenant.id,
            DailyAssistantStat.day >= today - timedelta(days=FACT_RETENTION_DAYS - 1),
            DailyAssistantStat.day <= today,
        ).distinct()
    ))
    for days_ago in range(FACT_RETENTION_DAYS - 1, -1, -1):
        day = today - timedelta(days=days_ago)
        if day in existing_days and local_day_bounds(day, tenant.timezone)[0] < cutoff:
            continue
        refresh_daily_assistant_stats(db, tenant, day)


def prune_dashboard_history(db: Session, *, now: datetime | None = None) -> None:
    current = now or datetime.now(UTC)
    cutoff = current - timedelta(days=FACT_RETENTION_DAYS + 2)
    db.execute(delete(UsageFact).where(UsageFact.started_at < cutoff))
    for tenant in db.scalars(select(Tenant)):
        local_cutoff = current.astimezone(ZoneInfo(tenant.timezone)).date() - timedelta(days=FACT_RETENTION_DAYS)
        db.execute(
            delete(DailyAssistantStat).where(
                DailyAssistantStat.tenant_id == tenant.id,
                DailyAssistantStat.day < local_cutoff,
            )
        )
        db.execute(
            delete(DailyAssistantActiveUser).where(
                DailyAssistantActiveUser.tenant_id == tenant.id,
                DailyAssistantActiveUser.day < local_cutoff,
            )
        )
    db.commit()
