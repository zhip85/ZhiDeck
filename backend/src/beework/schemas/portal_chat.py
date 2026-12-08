from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from beework.schemas.cross_end import ClientKey
from beework.schemas.portal_attachments import PortalAttachmentEntry


class PortalAppEntry(BaseModel):
    """What an employee sees of an app: never the resource type or the source (演进 PRD 10.1)."""

    id: UUID
    name: str
    description: str
    category: str
    icon: str
    featured: bool
    mode: str
    suggested_questions: list[str] = []  # what an empty conversation with this app offers (the agent's own list)


class PortalResourceEntry(BaseModel):
    """A KB / skill / chatflow the enterprise agent may use for this employee, for the app picker."""

    id: UUID
    name: str
    description: str
    kind: str
    app_id: UUID | None = None  # sub-agent resources map to a portal app


class PortalResourceList(BaseModel):
    items: list[PortalResourceEntry]


class AppLibrary(BaseModel):
    items: list[PortalAppEntry]  # featured first
    categories: list[str]  # of the apps this employee can see (not of the search result), for the filter chips
    total: int


class ChatRequest(BaseModel):
    app_id: UUID | None = None  # omitted: the portal's default agent answers (or the conversation's own app when continuing one)
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: UUID | None = None  # omitted: start a new conversation
    project_id: UUID | None = None  # only for a new conversation
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=5)
    stream: bool = True
    client_message_id: ClientKey | None = None

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("消息不能为空")
        return value

    @field_validator("attachment_ids")
    @classmethod
    def unique_attachments(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("附件不能重复")
        return value


class ChatConfirmation(BaseModel):
    approved: bool
    confirmation_seq: int = Field(ge=0, strict=True)


class ChatConfirmationResponse(BaseModel):
    status: str


class ChatReply(BaseModel):
    conversation_id: UUID
    run_id: UUID
    message: dict
    usage: dict


class ConversationEntry(BaseModel):
    id: UUID
    title: str
    app_id: UUID | None
    app_name: str | None
    project_id: UUID | None
    pinned: bool
    last_active_at: datetime
    readonly_reason: str | None = None
    readonly: bool  # the app was delisted or its source is gone: history stays, new messages do not


class ConversationList(BaseModel):
    items: list[ConversationEntry]
    total: int
    limit: int
    offset: int


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    pinned: bool | None = None
    project_id: UUID | None = None
    clear_project: bool = False  # move out of its project


class CitationEntry(BaseModel):
    document: str | None = None
    snippet: str | None = None
    kind: str = "document"


class FeedbackBody(BaseModel):
    value: Literal["up", "down"] | None  # null clears the rating


class MessageEntry(BaseModel):
    id: UUID
    seq: int
    role: str
    content: str
    feedback: Literal["up", "down"] | None = None
    citations: list[CitationEntry] = Field(default_factory=list)
    attachments: list[PortalAttachmentEntry] = Field(default_factory=list)
    created_at: datetime


class PendingChatConfirmation(BaseModel):
    run_id: UUID
    user_message_id: UUID | None = None
    seq: int
    confirmation_seq: int
    status: Literal["pending", "confirmed"] = "pending"
    tool: str | None = None
    description: str | None = None
    arguments: dict[str, Any] | None = None
    steps: list[str] = Field(default_factory=list)
    write_steps: list[dict[str, Any]] = Field(default_factory=list)


class MessageList(BaseModel):
    conversation: ConversationEntry
    messages: list[MessageEntry]
    pending_confirmation: PendingChatConfirmation | None = None


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("项目名称不能为空")
        return value


class ProjectEntry(BaseModel):
    id: UUID
    name: str
    description: str
    conversation_count: int
    updated_at: datetime
    last_used_at: datetime | None


class ProjectDetail(ProjectEntry):
    conversations: list[ConversationEntry]
