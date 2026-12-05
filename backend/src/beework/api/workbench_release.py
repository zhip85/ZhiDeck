"""Workbench release registry and the minimum-version gate (T-203/BC-01-E-MVP; PLAN 3.4, AC-BC01E-1).

Platform admins register released builds and choose the minimum version. The version check is the server-side
basis for the forced-upgrade page and stores every handshake it decides. Rollout ranges are V1 (BC-01-E-V1).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework.api.conventions import (
    ApiError,
    Page,
    Pagination,
    check_row_version,
    get_pagination,
    paginate,
    require_platform_admin,
)
from beework.auth import get_tenant_membership_for_own_state, require_csrf
from beework.db import get_db
from beework.models import AuditEvent, Membership, User, utc_now
from beework.models.workbench_release import (
    WorkbenchHandshake,
    WorkbenchRelease,
    WorkbenchVersionPolicy,
)
from beework.schemas.workbench_release import (
    HandshakeResponse,
    MinVersionResponse,
    MinVersionWrite,
    ReleaseCreate,
    ReleaseResponse,
    VersionCheckRequest,
    VersionCheckResponse,
)
from beework.workbench_release import POLICY_SCOPE, evaluate_client_version, latest_release

router = APIRouter()

STALE_DETAIL = "该对象已被其他人修改，请刷新后重试"


def _release_response(release: WorkbenchRelease) -> ReleaseResponse:
    return ReleaseResponse(
        id=str(release.id),
        version=release.version,
        download_url=release.download_url,
        sha256=release.sha256,
        notes=release.notes,
        created_at=release.created_at,
    )


def _min_version_response(db: Session) -> MinVersionResponse:
    policy = db.get(WorkbenchVersionPolicy, POLICY_SCOPE)
    latest = latest_release(db)
    return MinVersionResponse(
        min_version=policy.min_version if policy else None,
        row_version=policy.row_version if policy else 0,
        updated_by=policy.updated_by if policy else None,
        updated_at=policy.updated_at if policy else None,
        latest_version=latest.version if latest else None,
    )


@router.get("/platform/workbench/releases", response_model=Page[ReleaseResponse])
def list_releases(
    pagination: Pagination = Depends(get_pagination),
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[ReleaseResponse]:
    statement = select(WorkbenchRelease).order_by(WorkbenchRelease.created_at.desc(), WorkbenchRelease.id)
    items, total = paginate(db, statement, pagination)
    return Page[ReleaseResponse](
        items=[_release_response(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post("/platform/workbench/releases", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
def register_release(
    payload: ReleaseCreate,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ReleaseResponse:
    exists = db.scalar(select(WorkbenchRelease.id).where(WorkbenchRelease.version == payload.version))
    if exists is not None:
        raise ApiError(409, "workbench.version_exists", f"版本 {payload.version} 已登记")
    release = WorkbenchRelease(
        version=payload.version,
        download_url=payload.download_url,
        sha256=payload.sha256,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(release)
    db.add(
        AuditEvent(
            tenant_id=None,
            actor_user_id=user.id,
            action="workbench_release.registered",
            details={"version": payload.version},
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "workbench.version_exists", f"版本 {payload.version} 已登记") from None
    return _release_response(release)


@router.get("/platform/workbench/min-version", response_model=MinVersionResponse)
def get_min_version(
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> MinVersionResponse:
    return _min_version_response(db)


@router.put("/platform/workbench/min-version", response_model=MinVersionResponse)
def set_min_version(
    payload: MinVersionWrite,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> MinVersionResponse:
    registered = db.scalar(select(WorkbenchRelease.id).where(WorkbenchRelease.version == payload.min_version))
    if registered is None:
        raise ApiError(422, "workbench.release_not_registered", "最低版本必须是已登记的发布版本")
    editor = (user.display_name or user.email)[:64]
    policy = db.get(WorkbenchVersionPolicy, POLICY_SCOPE, with_for_update=True)
    previous = policy.min_version if policy is not None else ""
    if policy is None:
        if payload.row_version != 0:
            raise ApiError(409, "conflict.stale", STALE_DETAIL)
        policy = WorkbenchVersionPolicy(
            scope=POLICY_SCOPE, min_version=payload.min_version, row_version=1, updated_by=editor, updated_at=utc_now()
        )
        db.add(policy)
    else:
        check_row_version(policy, payload.row_version, db)
        policy.min_version = payload.min_version
        policy.row_version += 1
        policy.updated_by = editor
        policy.updated_at = utc_now()
    db.add(
        AuditEvent(
            tenant_id=None,
            actor_user_id=user.id,
            action="workbench_min_version.updated",
            details={"old_min_version": previous, "new_min_version": payload.min_version},
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "conflict.stale", STALE_DETAIL) from None
    return _min_version_response(db)


@router.get("/platform/workbench/handshakes", response_model=Page[HandshakeResponse])
def list_handshakes(
    tenant_id: UUID | None = Query(default=None),
    client_version: str | None = Query(default=None, max_length=32),
    decision: str | None = Query(default=None, pattern="^(allow|upgrade_required)$"),
    pagination: Pagination = Depends(get_pagination),
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[HandshakeResponse]:
    statement = select(WorkbenchHandshake)
    if tenant_id is not None:
        statement = statement.where(WorkbenchHandshake.tenant_id == tenant_id)
    if client_version:
        statement = statement.where(WorkbenchHandshake.client_version == client_version)
    if decision:
        statement = statement.where(WorkbenchHandshake.decision == decision)
    items, total = paginate(db, statement.order_by(WorkbenchHandshake.created_at.desc(), WorkbenchHandshake.id), pagination)
    return Page[HandshakeResponse](
        items=[
            HandshakeResponse(
                id=str(item.id),
                tenant_id=str(item.tenant_id),
                user_id=str(item.user_id) if item.user_id else None,
                device_ref=item.device_ref,
                client_version=item.client_version,
                min_version=item.min_version,
                decision=item.decision,
                created_at=item.created_at,
            )
            for item in items
        ],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post("/workbench/version-check", response_model=VersionCheckResponse)
def version_check(
    payload: VersionCheckRequest,
    # The check must still answer in a read-only workspace, so it uses the own-state membership dependency.
    membership: Membership = Depends(get_tenant_membership_for_own_state),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> VersionCheckResponse:
    result = evaluate_client_version(
        db,
        tenant_id=membership.tenant_id,
        user_id=membership.user_id,
        device_ref=payload.device_ref.strip(),
        client_version=payload.client_version,
    )
    db.commit()
    return VersionCheckResponse(
        decision=result.decision,
        client_version=result.client_version,
        min_version=result.min_version,
        latest_version=result.latest_version,
        upgrade_url=result.upgrade_url,
    )
