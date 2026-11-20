from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

Metric = Literal["accuracy", "grounding", "safety", "latency"]
Source = Literal["test_cases", "csv", "annotations"]


class EvaluationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    assistant_id: UUID
    version_id: UUID | None = None  # None = the draft
    source: Source = "test_cases"
    case_type: Literal["regression", "safety", "knowledge"] | None = None
    labels: list[Literal["correct", "incorrect_answer", "unsafe", "missing_knowledge"]] = Field(default_factory=list)
    csv: str | None = Field(default=None, max_length=500_000)
    metrics: list[Metric] = Field(default_factory=lambda: ["accuracy"], min_length=1)
    threshold: int = Field(default=85, ge=1, le=100)
    judge_model_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value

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


class Comparison(BaseModel):
    evaluation_id: UUID
    name: str
    overall: float | None
    scores: dict[str, float]
    created_at: datetime


class EvaluationDetail(EvaluationSummary):
    dataset: dict[str, Any]
    judge_model_id: UUID | None
    results: list[EvaluationItem]
    previous: Comparison | None
