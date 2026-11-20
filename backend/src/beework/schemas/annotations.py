from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

AnnotationLabel = Literal["correct", "incorrect_answer", "unsafe", "missing_knowledge"]
AnnotationStatus = Literal["pending", "resolved"]


class AnnotationCreate(BaseModel):
    conversation_id: UUID
    message_id: UUID
    label: AnnotationLabel
    note: str | None = Field(default=None, max_length=500)


class AnnotationUpdate(BaseModel):
    label: AnnotationLabel
    note: str | None = Field(default=None, max_length=500)
    status: AnnotationStatus = "pending"
    row_version: int


class AnnotationResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    message_id: UUID
    assistant_id: UUID
    assistant_name: str
    label: AnnotationLabel
    note: str | None
    status: AnnotationStatus
    annotated_by_name: str | None
    resolved_at: datetime | None
    generated_faq_id: UUID | None = None
    generated_test_case_id: UUID | None = None
    row_version: int
    created_at: datetime
    updated_at: datetime


class AnnotationPage(BaseModel):
    items: list[AnnotationResponse]
    total: int
    limit: int
    offset: int


class CreateFaqFromAnnotation(BaseModel):
    kb_id: UUID


class CreateTestCaseFromAnnotation(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    expected: str = Field(min_length=1, max_length=1000)
