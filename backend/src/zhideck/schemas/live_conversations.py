from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

Status = Literal["in_progress", "handoff", "resolved", "abandoned"]


class LiveConversation(BaseModel):
    """One row of the live-conversation table (OPS-002)."""

    id: UUID
    assistant_id: UUID
    assistant_name: str
    user_label: str  # the visitor's name, or their identity on the channel
    channel: str
    intent: str | None
    quality_score: int | None  # None while the conversation runs or before it was judged (shown as “—”)
    latency_ms: int | None  # mean time of the conversation's runs
    status: Status
    turns: int
    started_at: datetime
    last_active_at: datetime


class StatusCounts(BaseModel):
    in_progress: int = 0
    handoff: int = 0
    resolved: int = 0
    abandoned: int = 0


class LiveConversationPage(BaseModel):
    items: list[LiveConversation]
    total: int
    limit: int
    offset: int
    counts: StatusCounts  # per status, with every other filter applied (the status bar)


class PreviewStep(BaseModel):
    name: str
    status: str  # started | completed | failed
    duration_ms: int | None
    detail: str | None  # e.g. “路径 A · 查询订单”, “12 个分片”


class ConversationPreview(BaseModel):
    id: UUID
    status: Status
    started_at: datetime
    user_label: str
    channel: str
    country: str | None
    last_question: str | None
    run_id: UUID | None
    trace_available: bool
    steps: list[PreviewStep]


class DetailMessage(BaseModel):
    id: UUID
    seq: int
    role: str
    content: str
    feedback: str | None
    run_id: UUID | None
    trace_id: str | None
    citations: list[dict] | None
    created_at: datetime


class QualityDetail(BaseModel):
    understanding: int
    grounded: int
    resolved: int


class DetailUser(BaseModel):
    id: UUID | None
    name: str | None
    channel_type: str | None
    identity: str | None  # the identity on the channel, masked for viewers
    country: str | None
    vip: bool


class DetailMeta(BaseModel):
    assistant_version: str | None
    environment: str
    started_at: datetime
    ended_at: datetime | None
    turns: int
    tokens: int
    csat: float | None
    quality_score: int | None
    quality_detail: QualityDetail | None
    intent: str | None


class LiveConversationDetail(BaseModel):
    id: UUID
    assistant_id: UUID
    assistant_name: str
    status: Status
    channel: str
    user: DetailUser
    meta: DetailMeta
    messages: list[DetailMessage]
    can_intervene: bool
    can_export: bool
    can_delete_memory: bool
    can_annotate: bool
    can_delete_annotation: bool
    can_create_faq: bool
    can_create_test_case: bool


class MemoryItem(BaseModel):
    id: UUID
    file: str
    type: str | None
    content: str
    assistant_id: UUID | None
    created_at: datetime


class MemoryList(BaseModel):
    items: list[MemoryItem]
