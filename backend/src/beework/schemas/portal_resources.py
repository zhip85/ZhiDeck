"""Resource authorization is independent of the T-183 display/prompt protocol."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

KINDS = ["kb", "agent", "mcp_tool", "api_tool", "skill", "dify_workflow", "dify_chatflow"]


class ResourceBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_id: UUID
    version: str = Field(min_length=1, max_length=64)
    app_id: UUID | None = None


class ResourceDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bindings: list[ResourceBinding] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def distinct(self):
        if len({b.entry_id for b in self.bindings}) != len(self.bindings):
            raise ValueError("资源不能重复")
        return self


class ResourcePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    allowed_kinds: list[
        Literal["kb", "agent", "mcp_tool", "api_tool", "skill", "dify_workflow", "dify_chatflow"]
    ] = Field(default_factory=lambda: list(KINDS))
    max_tool_calls: int = Field(default=20, ge=1, le=100)
    timeout_seconds: int = Field(default=60, ge=5, le=300)


class ResourceWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=0)
    config: ResourceDraft


class PolicyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=0)
    config: ResourcePolicy


class ResourcePublish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=0)
    rollback_version_id: UUID | None = None


class ResourceAccessWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=0)
    enabled: bool
    audience: Literal["all", "orgs", "admins"] = "orgs"
    organization_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def scope_valid(self):
        if self.enabled and self.audience == "orgs" and not self.organization_ids:
            raise ValueError("请选择组织范围")
        if self.audience != "orgs" and self.organization_ids:
            raise ValueError("只有组织范围可以指定组织")
        return self
