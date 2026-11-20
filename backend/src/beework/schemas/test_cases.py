from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

CaseType = Literal["regression", "safety", "knowledge"]


class TestCaseWrite(BaseModel):
    """Status and results are not writable: they only come from test runs (AST-071)."""

    __test__ = False  # not a pytest/unittest test class

    name: str = Field(min_length=1, max_length=100)
    input: str = Field(min_length=1, max_length=2000)
    expected: str = Field(default="", max_length=1000)
    expected_route: str | None = Field(default=None, max_length=64)
    type: CaseType = "regression"
    row_version: int | None = None

    @field_validator("name", "input")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value

    @field_validator("expected")
    @classmethod
    def clean_expected(cls, value: str) -> str:
        return value.strip()

    @field_validator("expected_route")
    @classmethod
    def clean_expected_route(cls, value: str | None) -> str | None:
        if value is None or value == "l3":
            return value
        try:
            return str(UUID(value))
        except ValueError as exc:
            raise ValueError("期望路由必须是 l3 或有效的注册项编号") from exc

    @model_validator(mode="after")
    def require_expected_or_route(self) -> "TestCaseWrite":
        if not self.expected and self.expected_route is None:
            raise ValueError("回答评测需要填写期望；路由评测需要选择期望路由")
        return self


class TestCaseResponse(BaseModel):
    __test__ = False

    id: UUID
    name: str
    input: str
    expected: str
    expected_route: str | None
    type: str
    status: str
    run_state: str
    last_output: str | None
    last_reason: str | None
    last_target: str | None
    last_run_at: datetime | None
    row_version: int
    created_at: datetime
    updated_at: datetime


class TestRunItem(BaseModel):
    __test__ = False

    case_id: str
    name: str
    status: str
    reason: str
    output: str | None = None
    run_id: str | None = None


class TestRunResponse(BaseModel):
    __test__ = False

    id: UUID
    status: str
    target_label: str
    total: int
    completed: int
    passed: int
    failed: int
    results: list[TestRunItem]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TestCaseListResponse(BaseModel):
    __test__ = False

    items: list[TestCaseResponse]
    total: int
    passed: int
    failed: int
    not_run: int
    # The batch currently queued or running for this assistant, so progress survives a page reload.
    active_run: TestRunResponse | None
    limit: int


class StartTestRunRequest(BaseModel):
    # Omitted: every case of the assistant. Otherwise only these cases (the row "run" button sends one).
    case_ids: list[UUID] | None = Field(default=None, max_length=100)
    # Omitted: the editable draft. Otherwise a published version of the assistant.
    version_id: UUID | None = None


class StartTestRunResponse(BaseModel):
    run: TestRunResponse
