from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zhideck.api.assistants import _audit, _enabled_chat_models, _load, _visible_statement
from zhideck.api.conventions import ApiError
from zhideck.api.runs import _admit
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.entitlements import enforce_quota, ensure_entitlement
from zhideck.evaluations import (
    MAX_ITEMS,
    create_evaluation,
    expire_stale,
    export_csv,
    items_from_annotations,
    items_from_route_cases,
    items_from_test_cases,
    parse_csv,
    previous_of,
    route_analysis,
    route_cases_fingerprint,
)
from zhideck.models import Membership, PlatformModel
from zhideck.models.assistants import Assistant
from zhideck.models.evaluations import Evaluation
from zhideck.rbac import require_tenant_permission
from zhideck.runtime.errors import RuntimeFailure
from zhideck.schemas.evaluations import (
    Comparison,
    EvaluationCreate,
    EvaluationDetail,
    EvaluationItem,
    EvaluationListResponse,
    EvaluationSummary,
)
from zhideck.test_cases import resolve_target

router = APIRouter()
ACTIVE = ("queued", "running")


def _summary(evaluation: Evaluation, assistant_name: str) -> EvaluationSummary:
    return EvaluationSummary(
        id=evaluation.id, name=evaluation.name, assistant_id=evaluation.assistant_id, assistant_name=assistant_name,
        target_label=evaluation.target_label, status=evaluation.status, total=evaluation.total, completed=evaluation.completed,
        overall=evaluation.overall, threshold=evaluation.threshold, metrics=list(evaluation.metrics),
        mode=evaluation.dataset.get("mode", "reply"), scores=dict(evaluation.scores),
        error=evaluation.error, created_at=evaluation.created_at, finished_at=evaluation.finished_at,
    )


def _load_evaluation(db: Session, membership: Membership, evaluation_id: UUID, *, lock: bool = False) -> tuple[Evaluation, Assistant]:
    statement = select(Evaluation).where(Evaluation.id == evaluation_id, Evaluation.tenant_id == membership.tenant_id)
    evaluation = db.scalar(statement.with_for_update() if lock else statement)
    if evaluation is None:
        raise ApiError(404, "not_found", "未找到指定评测")
    assistant = _load(db, membership, evaluation.assistant_id)  # also enforces the member's assistant scope
    return evaluation, assistant


@router.get("/evaluations", response_model=EvaluationListResponse)
def list_evaluations(
    assistant_id: UUID | None = None,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    membership: Membership = Depends(require_tenant_permission("evaluations:view")),
    db: Session = Depends(get_db),
) -> EvaluationListResponse:
    expire_stale(db, membership.tenant_id)
    db.commit()
    visible = _visible_statement(select(Assistant.id).where(Assistant.tenant_id == membership.tenant_id), membership, db)
    statement = (
        select(Evaluation, Assistant.name)
        .join(Assistant, (Assistant.id == Evaluation.assistant_id) & (Assistant.tenant_id == Evaluation.tenant_id))
        .where(Evaluation.tenant_id == membership.tenant_id, Assistant.deleted_at.is_(None), Evaluation.assistant_id.in_(visible))
    )
    if assistant_id:
        statement = statement.where(Evaluation.assistant_id == assistant_id)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(statement.order_by(Evaluation.created_at.desc(), Evaluation.id).offset(offset).limit(limit)).all()
    return EvaluationListResponse(items=[_summary(evaluation, name) for evaluation, name in rows], total=total)


@router.post("/evaluations", response_model=EvaluationSummary, status_code=status.HTTP_202_ACCEPTED)
def create(
    payload: EvaluationCreate,
    membership: Membership = Depends(require_tenant_permission("evaluations:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> EvaluationSummary:
    assistant = _load(db, membership, payload.assistant_id)
    ensure_entitlement(db, assistant.tenant_id, "evaluations")
    _admit(db, membership, assistant)
    db.refresh(assistant, with_for_update=True)
    expire_stale(db, membership.tenant_id)
    busy = db.scalar(
        select(func.count()).select_from(Evaluation).where(
            Evaluation.assistant_id == assistant.id, Evaluation.tenant_id == assistant.tenant_id, Evaluation.status.in_(ACTIVE)
        )
    )
    if busy:
        raise ApiError(409, "evaluation.busy", "该智能体已有评测正在运行，请等待结束")
    if payload.mode == "route":
        try:
            items = items_from_route_cases(db, assistant)
        except ValueError as exc:
            raise ApiError(422, "evaluation.route_target", str(exc)) from exc
    elif payload.source == "csv":
        try:
            items = parse_csv(payload.csv or "")
        except ValueError as exc:
            raise ApiError(422, "evaluation.csv", str(exc)) from exc
    elif payload.source == "annotations":
        items = items_from_annotations(db, assistant, list(payload.labels))
    else:
        items = items_from_test_cases(db, assistant, payload.case_type)
    if not items:
        raise ApiError(422, "evaluation.empty", "数据集里没有可评测的内容")
    if len(items) > MAX_ITEMS:
        raise ApiError(422, "evaluation.too_large", f"单次评测最多 {MAX_ITEMS} 条")
    target = {"kind": "version", "version_id": str(payload.version_id)} if payload.version_id else {"kind": "draft"}
    if payload.mode == "route":
        target["draft_row_version"] = assistant.row_version
        target["route_cases_fingerprint"] = route_cases_fingerprint(db, assistant)
    try:
        _, _, label = resolve_target(db, assistant, target)
    except RuntimeFailure as exc:
        raise ApiError(409, exc.code, exc.message) from exc
    if payload.mode == "route" and payload.judge_model_id is not None:
        raise ApiError(422, "evaluation.judge_model", "路由评测请选择路由模型")
    if payload.mode == "reply" and payload.route_model_id is not None:
        raise ApiError(422, "evaluation.route_model", "回答评测不能指定路由模型")
    if payload.mode == "route" and payload.route_model_id is not None:
        models, _environment = _enabled_chat_models(db, assistant.tenant_id)
        if payload.route_model_id not in {model.id for model, _default in models}:
            raise ApiError(422, "evaluation.route_model", "请选择当前环境已启用的对话模型")
    if payload.mode == "reply" and payload.judge_model_id is not None:
        models, _environment = _enabled_chat_models(db, assistant.tenant_id)
        if payload.judge_model_id not in {model.id for model, _default in models}:
            raise ApiError(422, "evaluation.judge_model", "请选择当前环境已启用的对话模型")
    enforce_quota(db, membership.tenant_id, "monthly_points", 1, "本月模型点数已用完，请联系平台升级或等待下月重置")
    evaluation = create_evaluation(
        db, assistant, name=payload.name, target=target, target_label=label,
        dataset={
            "source": payload.source,
            "case_type": payload.case_type,
            "labels": list(payload.labels),
            **({"mode": "route"} if payload.mode == "route" else {}),
        },
        items=items,
        metrics=["route_accuracy"] if payload.mode == "route" else list(payload.metrics),
        threshold=payload.threshold,
        judge_model_id=payload.judge_model_id if payload.mode == "reply" else None,
        route_model_id=payload.route_model_id if payload.mode == "route" else None,
        user_id=membership.user_id,
    )
    _audit(db, membership, "evaluation.started", assistant, evaluation_id=str(evaluation.id), items=str(len(items)), target=label)
    db.commit()
    return _summary(evaluation, assistant.name)


@router.get("/evaluations/{evaluation_id}", response_model=EvaluationDetail)
def detail(
    evaluation_id: UUID, membership: Membership = Depends(require_tenant_permission("evaluations:view")), db: Session = Depends(get_db)
) -> EvaluationDetail:
    evaluation, assistant = _load_evaluation(db, membership, evaluation_id)
    previous = previous_of(db, evaluation)
    route_model = db.get(PlatformModel, evaluation.route_model_id) if evaluation.route_model_id else None
    return EvaluationDetail(
        **_summary(evaluation, assistant.name).model_dump(), dataset=dict(evaluation.dataset), judge_model_id=evaluation.judge_model_id,
        route_model_id=evaluation.route_model_id,
        route_model_name=route_model.display_name if route_model else None,
        route_analysis=route_analysis(evaluation.results) if evaluation.dataset.get("mode") == "route" else None,
        results=[EvaluationItem.model_validate(item) for item in evaluation.results],
        previous=Comparison(
            evaluation_id=previous.id, name=previous.name, overall=previous.overall, scores=dict(previous.scores), created_at=previous.created_at
        ) if previous else None,
    )


@router.post("/evaluations/{evaluation_id}/cancel", response_model=EvaluationSummary)
def cancel(
    evaluation_id: UUID, membership: Membership = Depends(require_tenant_permission("evaluations:edit")),
    _: None = Depends(require_csrf), db: Session = Depends(get_db),
) -> EvaluationSummary:
    evaluation, assistant = _load_evaluation(db, membership, evaluation_id, lock=True)
    if evaluation.status not in ACTIVE:
        raise ApiError(409, "evaluation.not_cancellable", "评测已结束")
    evaluation.cancel_requested = True
    db.commit()
    return _summary(evaluation, assistant.name)


@router.get("/evaluations/{evaluation_id}/export")
def export(
    evaluation_id: UUID, membership: Membership = Depends(require_tenant_permission("evaluations:view")), db: Session = Depends(get_db)
) -> Response:
    evaluation, _assistant = _load_evaluation(db, membership, evaluation_id)
    return Response(
        export_csv(evaluation), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation.id}.csv"'},
    )
