from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from beework.api.assistants import _scoped_role, _visible_statement
from beework.api.conventions import ApiError
from beework.db import get_db
from beework.models import AuditEvent, Membership, Organization, Tenant, User
from beework.models.assistants import Assistant
from beework.models.dashboard import DailyAssistantActiveUser, DailyAssistantStat
from beework.rbac import organization_subtree, require_tenant_permission
from beework.schemas.dashboard import (
    AssistantDashboardResponse,
    DashboardActivity,
    DashboardAssistantOption,
    DashboardAssistantPerformance,
    DashboardDay,
    DashboardFiltersResponse,
    DashboardMetric,
    DashboardOrganizationOption,
    DashboardOverviewResponse,
    DashboardReportResponse,
)

router = APIRouter()
ENVIRONMENTS = ("development", "staging", "production")
ACTIVITY_ACTIONS = (
    "assistant.created", "assistant.updated", "assistant.published", "assistant.rolled_back",
    "channel.published", "approval.approved", "approval.rejected",
)


def _authorized_assistants(db: Session, membership: Membership):
    statement = select(Assistant.id, Assistant.organization_id).where(
        Assistant.tenant_id == membership.tenant_id,
        Assistant.deleted_at.is_(None),
    )
    statement = _visible_statement(statement, membership, db)
    role = _scoped_role(db, membership)
    if role is not None and role.scope == "organization" and role.scope_organization_id is not None:
        statement = statement.where(
            Assistant.organization_id.in_(
                organization_subtree(db, membership.tenant_id, role.scope_organization_id)
            )
        )
    return statement


def _permitted_organizations(
    db: Session,
    membership: Membership,
    assistants: list[tuple[UUID, UUID]],
) -> list[DashboardOrganizationOption]:
    organizations = list(
        db.execute(
            select(Organization.id, Organization.parent_id, Organization.name).where(
                Organization.tenant_id == membership.tenant_id
            )
        )
    )
    by_id = {row.id: row for row in organizations}
    role = _scoped_role(db, membership)
    if role is None or role.scope == "tenant":
        permitted = set(by_id)
    elif role.scope == "organization" and role.scope_organization_id is not None:
        permitted = set(organization_subtree(db, membership.tenant_id, role.scope_organization_id))
    elif role.scope == "assistant":
        permitted = set()
        for _, organization_id in assistants:
            current = organization_id
            while current is not None and current in by_id:
                permitted.add(current)
                current = by_id[current].parent_id
    else:
        permitted = set()

    def depth(org_id: UUID) -> int:
        level, current = 0, by_id[org_id].parent_id
        while current is not None and current in by_id:
            level += 1
            current = by_id[current].parent_id
        return level

    return [
        DashboardOrganizationOption(id=org_id, name=by_id[org_id].name, parent_id=by_id[org_id].parent_id, depth=depth(org_id))
        for org_id in sorted(permitted, key=lambda value: (depth(value), by_id[value].name.casefold()))
    ]


def _validate_filters(
    db: Session,
    membership: Membership,
    organization_id: UUID | None,
    assistant_id: UUID | None,
) -> None:
    if assistant_id is not None:
        visible = db.scalar(
            _authorized_assistants(db, membership).where(Assistant.id == assistant_id).limit(1)
        )
        if visible is None:
            raise ApiError(404, "not_found", "未找到指定智能体")
    if organization_id is not None:
        organization = db.scalar(
            select(Organization.id).where(
                Organization.id == organization_id,
                Organization.tenant_id == membership.tenant_id,
            )
        )
        if organization is None:
            raise ApiError(404, "not_found", "未找到指定组织")
        assistants = list(db.execute(_authorized_assistants(db, membership)).all())
        permitted = _permitted_organizations(db, membership, assistants)
        if organization_id not in {item.id for item in permitted}:
            raise ApiError(404, "not_found", "未找到指定组织")


def _local_dates(
    start_date: date | None,
    end_date: date | None,
    timezone: str,
) -> tuple[date, date]:
    today = datetime.now(ZoneInfo(timezone)).date()
    end = end_date or today
    start = start_date or end - timedelta(days=29)
    if end < start:
        raise ApiError(422, "dashboard.invalid_period", "结束日期不能早于开始日期")
    if (end - start).days >= 365:
        raise ApiError(422, "dashboard.period_too_long", "时间范围最长为 365 天")
    return start, end


def _organization_scope(db: Session, membership: Membership) -> list[UUID] | None:
    role = _scoped_role(db, membership)
    if role is not None and role.scope == "organization" and role.scope_organization_id is not None:
        return list(organization_subtree(db, membership.tenant_id, role.scope_organization_id))
    return None


def _requires_known_organization(db: Session, membership: Membership, organization_id: UUID | None) -> bool:
    role = _scoped_role(db, membership)
    return organization_id is not None or (role is not None and role.scope != "tenant")


def _stats_statement(
    db: Session,
    membership: Membership,
    environment: str,
    start: date,
    end: date,
    organization_id: UUID | None,
    assistant_id: UUID | None,
):
    allowed = _authorized_assistants(db, membership).subquery()
    statement = select(DailyAssistantStat).where(
        DailyAssistantStat.tenant_id == membership.tenant_id,
        DailyAssistantStat.environment == environment,
        DailyAssistantStat.day >= start,
        DailyAssistantStat.day <= end,
        DailyAssistantStat.assistant_id.in_(select(allowed.c.id)),
    )
    if (org_scope := _organization_scope(db, membership)) is not None:
        statement = statement.where(DailyAssistantStat.organization_id.in_(org_scope))
    if _requires_known_organization(db, membership, organization_id):
        statement = statement.where(
            DailyAssistantStat.organization_verified.is_(True),
            DailyAssistantStat.organization_id.in_(
                select(Organization.id).where(Organization.tenant_id == membership.tenant_id)
            ),
        )
    if organization_id is not None:
        statement = statement.where(DailyAssistantStat.organization_id == organization_id)
    if assistant_id is not None:
        statement = statement.where(DailyAssistantStat.assistant_id == assistant_id)
    return statement


def _aggregate(
    db: Session,
    membership: Membership,
    environment: str,
    start: date,
    end: date,
    organization_id: UUID | None,
    assistant_id: UUID | None,
):
    statement = _stats_statement(db, membership, environment, start, end, organization_id, assistant_id)
    return db.execute(
        select(
            func.coalesce(func.sum(DailyAssistantStat.conversations), 0),
            func.coalesce(func.sum(DailyAssistantStat.ended), 0),
            func.coalesce(func.sum(DailyAssistantStat.resolved), 0),
            func.coalesce(func.sum(DailyAssistantStat.handoff), 0),
            func.coalesce(func.sum(DailyAssistantStat.abandoned), 0),
            func.coalesce(func.sum(DailyAssistantStat.points), 0),
            func.coalesce(func.sum(DailyAssistantStat.call_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.success_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_total_ms), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_count), 0),
        ).where(DailyAssistantStat.id.in_(select(statement.subquery().c.id)))
    ).one()


def _active_users(
    db: Session,
    membership: Membership,
    environment: str,
    start: date,
    end: date,
    organization_id: UUID | None,
    assistant_id: UUID | None,
) -> int:
    allowed = _authorized_assistants(db, membership).subquery()
    statement = select(func.count(func.distinct(DailyAssistantActiveUser.end_user_id))).where(
        DailyAssistantActiveUser.tenant_id == membership.tenant_id,
        DailyAssistantActiveUser.environment == environment,
        DailyAssistantActiveUser.day >= start,
        DailyAssistantActiveUser.day <= end,
        DailyAssistantActiveUser.assistant_id.in_(select(allowed.c.id)),
    )
    if (org_scope := _organization_scope(db, membership)) is not None:
        statement = statement.where(DailyAssistantActiveUser.organization_id.in_(org_scope))
    if _requires_known_organization(db, membership, organization_id):
        statement = statement.where(
            DailyAssistantActiveUser.organization_verified.is_(True),
            DailyAssistantActiveUser.organization_id.in_(
                select(Organization.id).where(Organization.tenant_id == membership.tenant_id)
            ),
        )
    if organization_id is not None:
        statement = statement.where(DailyAssistantActiveUser.organization_id == organization_id)
    if assistant_id is not None:
        statement = statement.where(DailyAssistantActiveUser.assistant_id == assistant_id)
    return db.scalar(statement) or 0


def _metric(row, active_users: int) -> DashboardMetric:
    (
        conversations, ended, resolved, handoff, abandoned, points, calls,
        successes, first_total, first_count,
    ) = row
    return DashboardMetric(
        conversations=conversations,
        ended=ended,
        resolved=resolved,
        handoff=handoff,
        abandoned=abandoned,
        active_users=active_users,
        points=Decimal(points),
        call_count=calls,
        success_count=successes,
        success_rate=successes / calls * 100 if calls else None,
        average_first_token_ms=first_total / first_count if first_count else None,
    )


def _daily(
    db: Session,
    membership: Membership,
    environment: str,
    start: date,
    end: date,
    organization_id: UUID | None,
    assistant_id: UUID | None,
) -> list[DashboardDay]:
    statement = _stats_statement(db, membership, environment, start, end, organization_id, assistant_id)
    rows = db.execute(
        select(
            DailyAssistantStat.day,
            func.coalesce(func.sum(DailyAssistantStat.conversations), 0),
            func.coalesce(func.sum(DailyAssistantStat.ended), 0),
            func.coalesce(func.sum(DailyAssistantStat.resolved), 0),
            func.coalesce(func.sum(DailyAssistantStat.handoff), 0),
            func.coalesce(func.sum(DailyAssistantStat.abandoned), 0),
            func.coalesce(func.sum(DailyAssistantStat.points), 0),
            func.coalesce(func.sum(DailyAssistantStat.call_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.success_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_total_ms), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_count), 0),
        )
        .where(DailyAssistantStat.id.in_(select(statement.subquery().c.id)))
        .group_by(DailyAssistantStat.day)
        .order_by(DailyAssistantStat.day)
    ).all()
    allowed = _authorized_assistants(db, membership).subquery()
    active_statement = select(
        DailyAssistantActiveUser.day,
        func.count(func.distinct(DailyAssistantActiveUser.end_user_id)),
    ).where(
        DailyAssistantActiveUser.tenant_id == membership.tenant_id,
        DailyAssistantActiveUser.environment == environment,
        DailyAssistantActiveUser.day >= start,
        DailyAssistantActiveUser.day <= end,
        DailyAssistantActiveUser.assistant_id.in_(select(allowed.c.id)),
    )
    if (org_scope := _organization_scope(db, membership)) is not None:
        active_statement = active_statement.where(DailyAssistantActiveUser.organization_id.in_(org_scope))
    if _requires_known_organization(db, membership, organization_id):
        active_statement = active_statement.where(
            DailyAssistantActiveUser.organization_verified.is_(True),
            DailyAssistantActiveUser.organization_id.in_(
                select(Organization.id).where(Organization.tenant_id == membership.tenant_id)
            ),
        )
    if organization_id is not None:
        active_statement = active_statement.where(
            DailyAssistantActiveUser.organization_id == organization_id
        )
    if assistant_id is not None:
        active_statement = active_statement.where(
            DailyAssistantActiveUser.assistant_id == assistant_id
        )
    active_by_day = dict(
        db.execute(active_statement.group_by(DailyAssistantActiveUser.day)).all()
    )
    by_day = {row[0]: row[1:] for row in rows}
    result = []
    current = start
    while current <= end:
        values = by_day.get(current, (0, 0, 0, 0, 0, Decimal(0), 0, 0, 0, 0))
        conversations, ended, resolved, handoff, abandoned, points, calls, successes, first_total, first_count = values
        result.append(
            DashboardDay(
                day=current,
                conversations=conversations,
                ended=ended,
                resolved=resolved,
                handoff=handoff,
                abandoned=abandoned,
                active_users=active_by_day.get(current, 0),
                points=Decimal(points),
                call_count=calls,
                success_count=successes,
                success_rate=successes / calls * 100 if calls else None,
                average_first_token_ms=first_total / first_count if first_count else None,
            )
        )
        current += timedelta(days=1)
    return result


def _assistant_performance(
    db: Session,
    membership: Membership,
    environment: str,
    start: date,
    end: date,
    organization_id: UUID | None,
    assistant_id: UUID | None,
) -> list[DashboardAssistantPerformance]:
    statement = _stats_statement(db, membership, environment, start, end, organization_id, assistant_id)
    rows = db.execute(
        select(
            Assistant.id,
            Assistant.name,
            Assistant.status,
            Assistant.organization_id,
            func.coalesce(func.sum(DailyAssistantStat.conversations), 0),
            func.coalesce(func.sum(DailyAssistantStat.ended), 0),
            func.coalesce(func.sum(DailyAssistantStat.resolved), 0),
            func.coalesce(func.sum(DailyAssistantStat.handoff), 0),
            func.coalesce(func.sum(DailyAssistantStat.abandoned), 0),
            func.coalesce(func.sum(DailyAssistantStat.points), 0),
            func.coalesce(func.sum(DailyAssistantStat.call_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.success_count), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_total_ms), 0),
            func.coalesce(func.sum(DailyAssistantStat.first_token_count), 0),
        )
        .join(DailyAssistantStat, DailyAssistantStat.assistant_id == Assistant.id)
        .where(DailyAssistantStat.id.in_(select(statement.subquery().c.id)))
        .group_by(Assistant.id, Assistant.name, Assistant.status, Assistant.organization_id)
        .order_by(func.sum(DailyAssistantStat.conversations).desc(), Assistant.name)
    ).all()
    allowed = _authorized_assistants(db, membership).subquery()
    active_query = select(
        DailyAssistantActiveUser.assistant_id,
        func.count(func.distinct(DailyAssistantActiveUser.end_user_id)),
    ).where(
        DailyAssistantActiveUser.tenant_id == membership.tenant_id,
        DailyAssistantActiveUser.environment == environment,
        DailyAssistantActiveUser.day >= start,
        DailyAssistantActiveUser.day <= end,
        DailyAssistantActiveUser.assistant_id.in_(select(allowed.c.id)),
    )
    if (org_scope := _organization_scope(db, membership)) is not None:
        active_query = active_query.where(DailyAssistantActiveUser.organization_id.in_(org_scope))
    if _requires_known_organization(db, membership, organization_id):
        active_query = active_query.where(
            DailyAssistantActiveUser.organization_verified.is_(True),
            DailyAssistantActiveUser.organization_id.in_(
                select(Organization.id).where(Organization.tenant_id == membership.tenant_id)
            ),
        )
    if organization_id is not None:
        active_query = active_query.where(
            DailyAssistantActiveUser.organization_id == organization_id
        )
    if assistant_id is not None:
        active_query = active_query.where(DailyAssistantActiveUser.assistant_id == assistant_id)
    active_query = active_query.group_by(DailyAssistantActiveUser.assistant_id)
    active_users = dict(db.execute(active_query).all())

    result = []
    for row in rows:
        (
            id_, name, status, org_id, conversations, ended, resolved, handoff, abandoned,
            points, calls, successes, first_total, first_count,
        ) = row
        result.append(
            DashboardAssistantPerformance(
                id=id_,
                name=name,
                status=status,
                organization_id=org_id,
                conversations=conversations,
                ended=ended,
                resolved=resolved,
                handoff=handoff,
                abandoned=abandoned,
                active_users=active_users.get(id_, 0),
                points=Decimal(points),
                call_count=calls,
                success_count=successes,
                success_rate=successes / calls * 100 if calls else None,
                resolution_rate=resolved / ended * 100 if ended else None,
                average_first_token_ms=first_total / first_count if first_count else None,
                points_per_call=Decimal(points) / calls if calls else None,
            )
        )
    return result


def _recent_activity(db: Session, membership: Membership) -> list[DashboardActivity]:
    actions = or_(
        AuditEvent.action.in_(ACTIVITY_ACTIONS),
        AuditEvent.action.like("knowledge.%"),
        AuditEvent.action.like("agent.%"),
    )
    role = _scoped_role(db, membership)
    if role is not None and role.scope != "tenant":
        visible_assistant_ids = [
            str(assistant_id)
            for assistant_id, _ in db.execute(_authorized_assistants(db, membership))
        ]
        if not visible_assistant_ids:
            return []
        actions = and_(
            actions,
            AuditEvent.details["assistant_id"].as_string().in_(visible_assistant_ids),
        )
    rows = db.execute(
        select(AuditEvent.id, AuditEvent.action, AuditEvent.description, User.display_name, AuditEvent.created_at)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(
            AuditEvent.tenant_id == membership.tenant_id,
            actions,
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(4)
    ).all()
    return [
        DashboardActivity(
            id=id_, action=action, description=description, actor_name=actor or "System", created_at=created_at
        )
        for id_, action, description, actor, created_at in rows
    ]


@router.get("/dashboard/filters", response_model=DashboardFiltersResponse)
def dashboard_filters(
    membership: Membership = Depends(require_tenant_permission("dashboard:view")),
    db: Session = Depends(get_db),
) -> DashboardFiltersResponse:
    tenant = db.get(Tenant, membership.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    assistants = list(db.execute(_authorized_assistants(db, membership)).all())
    organizations = _permitted_organizations(db, membership, assistants)
    permitted_ids = {organization.id for organization in organizations}
    assistant_ids = [assistant_id for assistant_id, _ in assistants]
    organizations_by_assistant: dict[UUID, set[UUID]] = {
        assistant_id: {organization_id} & permitted_ids for assistant_id, organization_id in assistants
    }
    if assistant_ids and permitted_ids:
        for assistant_id, organization_id in db.execute(
            select(DailyAssistantStat.assistant_id, DailyAssistantStat.organization_id)
            .where(
                DailyAssistantStat.tenant_id == membership.tenant_id,
                DailyAssistantStat.assistant_id.in_(assistant_ids),
                DailyAssistantStat.organization_id.in_(permitted_ids),
                DailyAssistantStat.organization_verified.is_(True),
            )
            .distinct()
        ):
            organizations_by_assistant[assistant_id].add(organization_id)
    return DashboardFiltersResponse(
        timezone=tenant.timezone,
        organizations=organizations,
        assistants=[
            DashboardAssistantOption(
                id=id_,
                name=name,
                status=status,
                organization_id=org_id,
                organization_ids=sorted(organizations_by_assistant[id_]),
            )
            for id_, name, status, org_id in db.execute(
                select(Assistant.id, Assistant.name, Assistant.status, Assistant.organization_id)
                .where(Assistant.id.in_(select(_authorized_assistants(db, membership).subquery().c.id)))
                .order_by(Assistant.name)
            )
        ],
    )


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def dashboard_overview(
    environment: Literal["development", "staging", "production"] = Query(default="production"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    organization_id: UUID | None = Query(default=None),
    assistant_id: UUID | None = Query(default=None),
    membership: Membership = Depends(require_tenant_permission("dashboard:view")),
    db: Session = Depends(get_db),
) -> DashboardOverviewResponse:
    tenant = db.get(Tenant, membership.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    start, end = _local_dates(start_date, end_date, tenant.timezone)
    _validate_filters(db, membership, organization_id, assistant_id)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - (end - start)
    current = _metric(
        _aggregate(db, membership, environment, start, end, organization_id, assistant_id),
        _active_users(db, membership, environment, start, end, organization_id, assistant_id),
    )
    previous = _metric(
        _aggregate(db, membership, environment, previous_start, previous_end, organization_id, assistant_id),
        _active_users(db, membership, environment, previous_start, previous_end, organization_id, assistant_id),
    )
    daily = _daily(db, membership, environment, start, end, organization_id, assistant_id)
    assistants = _assistant_performance(
        db, membership, environment, start, end, organization_id, assistant_id
    )
    trend_rows = db.execute(
        select(
            DailyAssistantStat.assistant_id,
            DailyAssistantStat.day,
            func.coalesce(func.sum(DailyAssistantStat.conversations), 0),
        )
        .where(
            DailyAssistantStat.id.in_(
                select(
                    _stats_statement(
                        db, membership, environment, start, end, organization_id, assistant_id
                    ).subquery().c.id
                )
            )
        )
        .group_by(DailyAssistantStat.assistant_id, DailyAssistantStat.day)
    ).all()
    trends: dict[UUID, dict[date, int]] = {}
    for assistant_key, day, count in trend_rows:
        trends.setdefault(assistant_key, {})[day] = count
    for item in assistants:
        item.trend = [trends.get(item.id, {}).get(day.day, 0) for day in daily]
    top = sorted(assistants, key=lambda item: (-item.conversations, item.name.casefold()))[:5]
    return DashboardOverviewResponse(
        timezone=tenant.timezone,
        start_date=start,
        end_date=end,
        current=current,
        previous=previous,
        daily=daily,
        top_assistants=top,
        recent_activity=_recent_activity(db, membership),
    )


@router.get("/dashboard/report", response_model=DashboardReportResponse)
def dashboard_report(
    environment: Literal["development", "staging", "production"] = Query(default="production"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    organization_id: UUID | None = Query(default=None),
    assistant_id: UUID | None = Query(default=None),
    membership: Membership = Depends(require_tenant_permission("dashboard:view")),
    db: Session = Depends(get_db),
) -> DashboardReportResponse:
    tenant = db.get(Tenant, membership.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    start, end = _local_dates(start_date, end_date, tenant.timezone)
    _validate_filters(db, membership, organization_id, assistant_id)
    return DashboardReportResponse(
        timezone=tenant.timezone,
        start_date=start,
        end_date=end,
        daily=_daily(db, membership, environment, start, end, organization_id, assistant_id),
        assistants=_assistant_performance(db, membership, environment, start, end, organization_id, assistant_id),
    )


@router.get("/dashboard/assistants/{assistant_id}", response_model=AssistantDashboardResponse)
def assistant_dashboard(
    assistant_id: UUID,
    environment: Literal["development", "staging", "production"] = Query(default="production"),
    membership: Membership = Depends(require_tenant_permission("dashboard:view")),
    db: Session = Depends(get_db),
) -> AssistantDashboardResponse:
    tenant = db.get(Tenant, membership.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    if db.scalar(
        _authorized_assistants(db, membership).where(Assistant.id == assistant_id).limit(1)
    ) is None:
        raise ApiError(404, "not_found", "未找到指定智能体")
    today = datetime.now(ZoneInfo(tenant.timezone)).date()
    month_start = today.replace(day=1)
    previous_end = month_start - timedelta(days=1)

    def month_performance(start: date, end: date) -> DashboardAssistantPerformance | None:
        assistants = _assistant_performance(db, membership, environment, start, end, None, assistant_id)
        if not assistants:
            return None
        stats = _stats_statement(db, membership, environment, start, end, None, assistant_id).subquery()
        total, count, missing = db.execute(select(
            func.sum(stats.c.response_total_ms),
            func.sum(stats.c.response_count),
            func.sum(case((and_(stats.c.call_count > 0, stats.c.response_count.is_(None)), 1), else_=0)),
        )).one()
        assistants[0].average_response_ms = total / count if count and not missing else None
        return assistants[0]

    month = month_performance(month_start, today)
    previous_month = month_performance(previous_end.replace(day=1), previous_end)
    trend_start = today - timedelta(days=13)
    trend = _daily(db, membership, environment, trend_start, today, None, assistant_id)
    if month is None:
        name, status, organization_id = db.execute(
            _visible_statement(
                select(Assistant.name, Assistant.status, Assistant.organization_id).where(
                    Assistant.id == assistant_id,
                    Assistant.tenant_id == membership.tenant_id,
                    Assistant.deleted_at.is_(None),
                ),
                membership,
                db,
            )
        ).one()
        month = DashboardAssistantPerformance(
            id=assistant_id,
            name=name,
            status=status,
            organization_id=organization_id,
            conversations=0,
            ended=0,
            resolved=0,
            handoff=0,
            abandoned=0,
            active_users=0,
            points=Decimal(0),
            call_count=0,
            success_count=0,
            success_rate=None,
            resolution_rate=None,
            average_first_token_ms=None,
            average_response_ms=None,
            points_per_call=None,
        )
    return AssistantDashboardResponse(
        timezone=tenant.timezone, month=month, previous_month=previous_month, trend=trend
    )
