from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class DashboardOrganizationOption(BaseModel):
    id: UUID
    name: str
    parent_id: UUID | None
    depth: int


class DashboardAssistantOption(BaseModel):
    id: UUID
    name: str
    status: str
    organization_id: UUID
    organization_ids: list[UUID]


class DashboardFiltersResponse(BaseModel):
    timezone: str
    organizations: list[DashboardOrganizationOption]
    assistants: list[DashboardAssistantOption]


class DashboardMetric(BaseModel):
    conversations: int
    ended: int
    resolved: int
    handoff: int
    abandoned: int
    active_users: int
    points: Decimal
    call_count: int
    success_count: int
    success_rate: float | None
    average_first_token_ms: float | None


class DashboardDay(DashboardMetric):
    day: date


class DashboardAssistantPerformance(BaseModel):
    id: UUID
    name: str
    status: str
    organization_id: UUID
    conversations: int
    ended: int
    resolved: int
    handoff: int
    abandoned: int
    active_users: int
    points: Decimal
    call_count: int
    success_count: int
    success_rate: float | None
    resolution_rate: float | None
    average_first_token_ms: float | None
    average_response_ms: float | None = None
    points_per_call: Decimal | None = None
    trend: list[int] = Field(default_factory=list)


class DashboardActivity(BaseModel):
    id: UUID
    action: str
    description: str
    actor_name: str
    created_at: datetime


class DashboardOverviewResponse(BaseModel):
    timezone: str
    start_date: date
    end_date: date
    current: DashboardMetric
    previous: DashboardMetric
    daily: list[DashboardDay]
    top_assistants: list[DashboardAssistantPerformance]
    recent_activity: list[DashboardActivity]


class DashboardReportResponse(BaseModel):
    timezone: str
    start_date: date
    end_date: date
    daily: list[DashboardDay]
    assistants: list[DashboardAssistantPerformance]


class AssistantDashboardResponse(BaseModel):
    timezone: str
    month: DashboardAssistantPerformance
    previous_month: DashboardAssistantPerformance | None
    trend: list[DashboardDay]
