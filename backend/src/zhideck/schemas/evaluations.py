from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

Metric = Literal["accuracy", "grounding", "safety", "latency"]
Source = Literal["test_cases", "csv", "annotations"]
EvaluationMode = Literal["reply", "route"]


class EvaluationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    assistant_id: UUID
    version_id: UUID | None = None  # None = the draft
    mode: EvaluationMode = "reply"
    source: Source = "test_cases"
    case_type: Literal["regression", "safety", "knowledge"] | None = None
    labels: list[Literal["correct", "incorrect_answer", "unsafe", "missing_knowledge"]] = Field(default_factory=list)
    csv: str | None = Field(default=None, max_length=500_000)
    metrics: list[Metric] = Field(default_factory=lambda: ["accuracy"], min_length=1)
    threshold: int = Field(default=85, ge=1, le=100)
    judge_model_id: UUID | None = None
    route_model_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def route_default_threshold(cls, value: Any) -> Any:
        if isinstance(value, dict) and value.get("mode") == "route" and "threshold" not in value:
            return {**value, "threshold": 95}
        return value

    @field_validator("name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value

    @model_validator(mode="after")
    def route_mode_uses_test_cases(self) -> "EvaluationCreate":
        if self.mode == "route" and (self.source != "test_cases" or self.version_id is not None):
            raise ValueError("路由评测仅支持当前草稿中的路由测试用例")
        return self

    @field_validator("metrics")
    @classmethod
    def unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class EvaluationSummary(BaseModel):
    id: UUID
    name: str
    assistant_id: UUID
    assistant_name: str
    target_label: str
    status: str
    total: int
    completed: int
    overall: float | None
    threshold: int
    metrics: list[str]
    mode: EvaluationMode
    scores: dict[str, float]
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class EvaluationListResponse(BaseModel):
    items: list[EvaluationSummary]
    total: int


class EvaluationItem(BaseModel):
    index: int
    input: str
    expected: str = ""
    type: str = "regression"
    status: str
    scores: dict[str, bool]
    output: str | None = None
    reason: str = ""
    run_id: str | None = None
    latency_ms: int | None = None
    expected_route: str | None = None
    expected_route_name: str | None = None
    predicted_route: str | None = None
    predicted_route_name: str | None = None
    confidence: float | None = None
    second_confidence: float | None = None
    direct_eligible: bool | None = None
    margin: float | None = None


class Comparison(BaseModel):
    evaluation_id: UUID
    name: str
    overall: float | None
    scores: dict[str, float]
    created_at: datetime


class EvaluationDetail(EvaluationSummary):
    dataset: dict[str, Any]
    judge_model_id: UUID | None
    route_model_id: UUID | None = None
    route_model_name: str | None = None
    route_analysis: dict[str, Any] | None = None
    results: list[EvaluationItem]
    previous: Comparison | None
