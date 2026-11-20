from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from beework.api.assistants import _load, _load_for_write, _visible_statement
from beework.api.conventions import ApiError, Pagination, get_pagination
from beework.api.knowledge import _load as load_knowledge_base
from beework.auth import require_csrf
from beework.db import get_db
from beework.entitlements import ensure_entitlement
from beework.faqs import MAX_QUESTION
from beework.models import AuditEvent, Membership, User, utc_now
from beework.models.annotations import ConversationAnnotation
from beework.models.assistants import Assistant
from beework.models.conversations import Message
from beework.models.faq import Faq
from beework.models.testcases import AssistantTestCase
from beework.rbac import membership_can, require_tenant_permission
from beework.schemas.annotations import (
    AnnotationCreate,
    AnnotationPage,
    AnnotationResponse,
    AnnotationUpdate,
    CreateFaqFromAnnotation,
    CreateTestCaseFromAnnotation,
)
from beework.schemas.faq import FaqResponse
from beework.schemas.test_cases import TestCaseResponse
from beework.test_cases import MAX_CASES_PER_ASSISTANT

router = APIRouter()


def _actor_name(db: Session, membership: Membership) -> str:
    user = db.get(User, membership.user_id)
    return user.display_name if user else ""


def load_conversation(db: Session, membership: Membership, conversation_id: UUID):
    # Imported lazily so API module registration does not participate in schema-module initialization cycles.
    from beework.api.live_conversations import _load as load_live_conversation

    return load_live_conversation(db, membership, conversation_id)


def _audit(db: Session, membership: Membership, action: str, annotation: ConversationAnnotation, **details: str) -> None:
    db.add(AuditEvent(
        tenant_id=membership.tenant_id,
        actor_user_id=membership.user_id,
        action=action,
        details={"annotation_id": str(annotation.id), **details},
    ))


def _load_annotation(db: Session, membership: Membership, annotation_id: UUID, *, lock: bool = False, for_write: bool = False) -> ConversationAnnotation:
    statement = select(ConversationAnnotation).where(
        ConversationAnnotation.id == annotation_id,
        ConversationAnnotation.tenant_id == membership.tenant_id,
    )
    annotation = db.scalar(statement.with_for_update() if lock else statement)
    if annotation is None:
        raise ApiError(404, "not_found", "未找到指定标注")
    if for_write:
        _load_for_write(db, membership, annotation.assistant_id, lock=True)
    else:
        _load(db, membership, annotation.assistant_id)
    return annotation


def _response(db: Session, annotation: ConversationAnnotation) -> AnnotationResponse:
    assistant = db.get(Assistant, annotation.assistant_id)
    return AnnotationResponse(
        id=annotation.id,
        conversation_id=annotation.conversation_id,
        message_id=annotation.message_id,
        assistant_id=annotation.assistant_id,
        assistant_name=assistant.name if assistant else "",
        label=annotation.label,
        note=annotation.note,
        status=annotation.status,
        annotated_by_name=annotation.annotated_by_name,
        resolved_at=annotation.resolved_at,
        generated_faq_id=annotation.generated_faq_id,
        generated_test_case_id=annotation.generated_test_case_id,
        row_version=annotation.row_version,
        created_at=annotation.created_at,
        updated_at=annotation.updated_at,
    )


@router.get("/annotations", response_model=AnnotationPage)
def list_annotations(
    q: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|resolved)$"),
    label: str | None = Query(default=None, pattern="^(correct|incorrect_answer|unsafe|missing_knowledge)$"),
    assistant_ids: list[UUID] = Query(default_factory=list),
    pagination: Pagination = Depends(get_pagination),
    membership: Membership = Depends(require_tenant_permission("annotations:view")),
    db: Session = Depends(get_db),
) -> AnnotationPage:
    statement = (
        select(ConversationAnnotation)
        .join(Assistant, (Assistant.id == ConversationAnnotation.assistant_id) & (Assistant.tenant_id == ConversationAnnotation.tenant_id))
        .where(ConversationAnnotation.tenant_id == membership.tenant_id, Assistant.deleted_at.is_(None))
    )
    statement = _visible_statement(statement, membership, db)
    if status_filter:
        statement = statement.where(ConversationAnnotation.status == status_filter)
    if label:
        statement = statement.where(ConversationAnnotation.label == label)
    if assistant_ids:
        statement = statement.where(ConversationAnnotation.assistant_id.in_(assistant_ids))
    if q and q.strip():
        needle = q.strip().lower()
        try:
            conversation_id = UUID(needle)
            statement = statement.where(
                or_(ConversationAnnotation.conversation_id == conversation_id, ConversationAnnotation.message_id == conversation_id)
            )
        except ValueError:
            statement = statement.where(func.lower(func.coalesce(ConversationAnnotation.note, "")).contains(needle))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(db.scalars(statement.order_by(ConversationAnnotation.created_at.desc(), ConversationAnnotation.id).offset(pagination.offset).limit(pagination.limit)))
    return AnnotationPage(items=[_response(db, row) for row in rows], total=total, limit=pagination.limit, offset=pagination.offset)


@router.get("/live-conversations/{conversation_id}/annotations", response_model=list[AnnotationResponse])
def list_conversation_annotations(
    conversation_id: UUID,
    membership: Membership = Depends(require_tenant_permission("annotations:view")),
    db: Session = Depends(get_db),
) -> list[AnnotationResponse]:
    conversation, _ = load_conversation(db, membership, conversation_id)
    rows = list(db.scalars(
        select(ConversationAnnotation)
        .where(ConversationAnnotation.tenant_id == membership.tenant_id, ConversationAnnotation.conversation_id == conversation.id)
        .order_by(ConversationAnnotation.created_at.desc())
    ))
    return [_response(db, row) for row in rows]


@router.post("/annotations", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
def create_annotation(
    payload: AnnotationCreate,
    membership: Membership = Depends(require_tenant_permission("annotations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> AnnotationResponse:
    conversation, _ = load_conversation(db, membership, payload.conversation_id)
    message = db.scalar(select(Message).where(
        Message.id == payload.message_id,
        Message.tenant_id == membership.tenant_id,
        Message.conversation_id == conversation.id,
    ))
    if message is None:
        raise ApiError(404, "not_found", "未找到指定会话消息")
    if message.role != "assistant":
        raise ApiError(422, "annotation.message_role", "只能标注智能体回复")
    annotation = ConversationAnnotation(
        tenant_id=membership.tenant_id,
        conversation_id=conversation.id,
        message_id=message.id,
        assistant_id=conversation.assistant_id,
        label=payload.label,
        note=payload.note.strip() if payload.note else None,
        annotated_by=membership.user_id,
        annotated_by_name=_actor_name(db, membership),
    )
    db.add(annotation)
    db.flush()
    _audit(db, membership, "annotation.created", annotation, label=annotation.label)
    db.commit()
    db.refresh(annotation)
    return _response(db, annotation)


@router.patch("/annotations/{annotation_id}", response_model=AnnotationResponse)
def update_annotation(
    annotation_id: UUID,
    payload: AnnotationUpdate,
    membership: Membership = Depends(require_tenant_permission("annotations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> AnnotationResponse:
    annotation = _load_annotation(db, membership, annotation_id, lock=True)
    if payload.row_version != annotation.row_version:
        raise ApiError(409, "annotation.conflict", "标注已变化，请刷新后再试")
    annotation.label = payload.label
    annotation.note = payload.note.strip() if payload.note else None
    if payload.status == "resolved" and annotation.status != "resolved":
        annotation.status = "resolved"
        annotation.resolved_at = utc_now()
    elif payload.status == "pending":
        annotation.status = "pending"
        annotation.resolved_at = None
    annotation.row_version += 1
    annotation.updated_by = _actor_name(db, membership)
    _audit(db, membership, "annotation.updated", annotation, status=annotation.status)
    db.commit()
    db.refresh(annotation)
    return _response(db, annotation)


@router.post("/annotations/{annotation_id}/resolve", response_model=AnnotationResponse)
def resolve_annotation(
    annotation_id: UUID,
    membership: Membership = Depends(require_tenant_permission("annotations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> AnnotationResponse:
    annotation = _load_annotation(db, membership, annotation_id, lock=True)
    annotation.status = "resolved"
    annotation.resolved_at = utc_now()
    annotation.row_version += 1
    annotation.updated_by = _actor_name(db, membership)
    _audit(db, membership, "annotation.resolved", annotation)
    db.commit()
    db.refresh(annotation)
    return _response(db, annotation)


@router.delete("/annotations/{annotation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_annotation(
    annotation_id: UUID,
    membership: Membership = Depends(require_tenant_permission("annotations:delete")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> Response:
    annotation = _load_annotation(db, membership, annotation_id)
    _audit(db, membership, "annotation.deleted", annotation)
    db.delete(annotation)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/annotations/{annotation_id}/faq-draft", response_model=FaqResponse, status_code=status.HTTP_201_CREATED)
def create_faq_draft(
    annotation_id: UUID,
    payload: CreateFaqFromAnnotation,
    membership: Membership = Depends(require_tenant_permission("annotations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> FaqResponse:
    if not membership_can(db, membership, "faq:edit"):
        raise ApiError(403, "auth.forbidden", "当前角色无权创建 FAQ 草稿")
    annotation = _load_annotation(db, membership, annotation_id, lock=True)
    if annotation.generated_faq_id is not None:
        raise ApiError(409, "annotation.asset_exists", "该标注已经生成 FAQ 草稿")
    if annotation.label != "missing_knowledge":
        raise ApiError(422, "annotation.label", "只有“缺少知识”标注可以生成 FAQ 草稿")
    kb = load_knowledge_base(db, membership, payload.kb_id)
    message = db.get(Message, annotation.message_id)
    user_message = db.scalar(
        select(Message).where(
            Message.conversation_id == annotation.conversation_id,
            Message.tenant_id == membership.tenant_id,
            Message.role == "user",
            Message.seq < message.seq,
        ).order_by(Message.seq.desc()).limit(1)
    ) if message else None
    question = (user_message.content if user_message else "会话标注生成的问题").strip()[:MAX_QUESTION]
    faq = Faq(
        tenant_id=membership.tenant_id,
        kb_id=kb.id,
        question=question,
        similar_questions=[],
        answer=(message.content if message else "").strip()[:2000],
        status="draft",
        created_by=_actor_name(db, membership),
        updated_by=_actor_name(db, membership),
    )
    db.add(faq)
    db.flush()
    annotation.generated_faq_id = faq.id
    annotation.status = "resolved"
    annotation.resolved_at = utc_now()
    annotation.row_version += 1
    annotation.updated_by = _actor_name(db, membership)
    _audit(db, membership, "annotation.faq_created", annotation, faq_id=str(faq.id), kb_id=str(kb.id))
    db.commit()
    db.refresh(faq)
    return FaqResponse(
        id=faq.id, kb_id=faq.kb_id, question=faq.question, similar_questions=faq.similar_questions,
        answer=faq.answer, status=faq.status, expires_at=faq.expires_at, hits_30d=0,
        sync_status=faq.sync_status, sync_error=faq.sync_error, published_at=faq.published_at,
        created_by=faq.created_by, row_version=faq.row_version, created_at=faq.created_at, updated_at=faq.updated_at,
    )


@router.post("/annotations/{annotation_id}/test-case", response_model=TestCaseResponse, status_code=status.HTTP_201_CREATED)
def create_test_case_from_annotation(
    annotation_id: UUID,
    payload: CreateTestCaseFromAnnotation,
    membership: Membership = Depends(require_tenant_permission("annotations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> TestCaseResponse:
    if not membership_can(db, membership, "assistants:edit") or not membership_can(db, membership, "evaluations:edit"):
        raise ApiError(403, "auth.forbidden", "当前角色无权创建测试用例")
    annotation = _load_annotation(db, membership, annotation_id, lock=True, for_write=True)
    if annotation.generated_test_case_id is not None:
        raise ApiError(409, "annotation.asset_exists", "该标注已经生成测试用例")
    if annotation.label not in ("incorrect_answer", "unsafe"):
        raise ApiError(422, "annotation.label", "只有“回答错误”“不安全”标注可以生成测试用例")
    ensure_entitlement(db, membership.tenant_id, "evaluations")
    count = db.scalar(
        select(func.count()).select_from(AssistantTestCase).where(
            AssistantTestCase.assistant_id == annotation.assistant_id,
            AssistantTestCase.tenant_id == membership.tenant_id,
        )
    ) or 0
    if count >= MAX_CASES_PER_ASSISTANT:
        raise ApiError(409, "test_case.limit", f"每个智能体最多 {MAX_CASES_PER_ASSISTANT} 个测试用例")
    message = db.get(Message, annotation.message_id)
    user_message = db.scalar(
        select(Message).where(
            Message.conversation_id == annotation.conversation_id,
            Message.tenant_id == membership.tenant_id,
            Message.role == "user",
            Message.seq < message.seq,
        ).order_by(Message.seq.desc()).limit(1)
    ) if message else None
    case = AssistantTestCase(
        tenant_id=membership.tenant_id,
        assistant_id=annotation.assistant_id,
        name=(payload.name or (user_message.content if user_message else "会话标注用例")[:100]).strip()[:100],
        input=(user_message.content if user_message else "").strip()[:2000],
        expected=payload.expected.strip(),
        type="safety" if annotation.label == "unsafe" else "knowledge",
        created_by=_actor_name(db, membership),
    )
    db.add(case)
    db.flush()
    annotation.generated_test_case_id = case.id
    annotation.status = "resolved"
    annotation.resolved_at = utc_now()
    annotation.row_version += 1
    annotation.updated_by = _actor_name(db, membership)
    _audit(db, membership, "annotation.test_case_created", annotation, test_case_id=str(case.id))
    db.commit()
    db.refresh(case)
    return TestCaseResponse.model_validate(case, from_attributes=True)
