"""Published portal Agent configuration; resource grants belong to T-184."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PortalAgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="企业 AI", min_length=1, max_length=50)
    icon: Literal["sparkles", "bot", "briefcase"] = "sparkles"
    welcome: str = Field(default="", max_length=500)
    input_placeholder: str = Field(default="", max_length=100)
    suggested_questions: list[str] = Field(default_factory=list, max_length=6)
    base_prompt: str = Field(default="你是企业 AI，帮助员工进行问答、写作和总结。", max_length=4000)
    answer_style: Literal["concise", "balanced", "detailed"] = "balanced"
    model_policy: Literal["tenant_default", "prefer_model"] = "tenant_default"
    model_id: UUID | None = None

    @model_validator(mode="after")
    def validate_model(self):
        if (self.model_policy == "prefer_model") != (self.model_id is not None):
            raise ValueError("优先模型策略必须指定模型，租户默认策略不能指定模型")
        if not self.name.strip() or not self.icon.strip() or not self.base_prompt.strip():
            raise ValueError("名称和图标不能为空")
        if any(not q.strip() or len(q) > 200 for q in self.suggested_questions):
            raise ValueError("建议问题必须为 1–200 字符")
        return self


class PortalAgentOverrides(BaseModel):
    """Omitted keys inherit; empty strings and lists explicitly clear values."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50, default="企业 AI")
    icon: Literal["sparkles", "bot", "briefcase"] = "sparkles"
    welcome: str = Field(default="", max_length=500)
    input_placeholder: str = Field(default="", max_length=100)
    suggested_questions: list[str] = Field(default_factory=list, max_length=6)
    answer_style: Literal["concise", "balanced", "detailed"] = "balanced"
    mode: Literal["builtin", "legacy_assistant"] = "builtin"
    legacy_assistant_id: UUID | None = None
    additional_prompt: str = Field(default="", max_length=3900)
    model_id: UUID | None = None


class PortalAgentDraftWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=0)
    config: dict


class PortalAgentPublish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(ge=1)
    platform_version_id: UUID | None = None
    rollback_version_id: UUID | None = None


class PortalAgentTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: dict
    message: str = Field(min_length=1, max_length=4000)
