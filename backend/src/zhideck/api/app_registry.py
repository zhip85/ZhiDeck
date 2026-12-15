"""Application registry: app entries, credentials and the call-binding check (T-204/BC-02-A).

Platform side only (management tier L1). Tenant-side permission points and module mounting belong to BC-02-C.
"""

from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from zhideck import app_service as apps
from zhideck.api.common import lock_tenant
from zhideck.api.conventions import (
    ApiError,
    Page,
    Pagination,
    check_row_version,
    get_pagination,
    normalize_name,
    paginate,
    require_platform_admin,
)
from zhideck.api_keys import SERVING_STATUSES
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.models import AuditEvent, User, utc_now
from zhideck.models.app_management import AppMount
from zhideck.models.app_registry import AppCredential, RegisteredApp, aware
from zhideck.schemas.app_registry import (
    AppCallVerifyResponse,
    AppCreateRequest,
    AppOfflineRequest,
    AppResponse,
    AppUpdateRequest,
    CredentialIssueRequest,
    CredentialIssueResponse,
    CredentialResponse,
    CredentialRevokeRequest,
    CredentialRotateRequest,
)

router = APIRouter()


def _get_app(db: Session, app_id: UUID, lock: bool = False) -> RegisteredApp:
    statement = select(RegisteredApp).where(RegisteredApp.id == app_id)
    if lock:
        statement = statement.with_for_update()
    app = db.scalar(statement)
    if app is None:
        raise ApiError(404, 'not_found', '未找到指定应用')
    return app


def _get_credential(db: Session, app_id: UUID, credential_id: UUID) -> AppCredential:
    credential = db.get(AppCredential, credential_id)
    if credential is None or credential.app_id != app_id:  # a credential of another app is not revealed
        raise ApiError(404, 'not_found', '未找到指定凭证')
    return credential


def _audit_credential(db: Session, user: User, action: str, credential: AppCredential, app: RegisteredApp, **extra: str) -> None:
    """A platform operation on a tenant's credential is audited in the tenant's trail and in the platform's. No secrets."""
    details = {
        'app_id': str(app.id), 'app_key': app.app_key, 'credential_id': str(credential.id),
        'channel_id': credential.channel_id, 'masked': credential.masked, **extra,
    }
    db.add(AuditEvent(tenant_id=credential.tenant_id, actor_user_id=user.id, action=action, details=details))
    db.add(AuditEvent(tenant_id=None, actor_user_id=user.id, action=action, details={
        **details, 'target_tenant_id': str(credential.tenant_id),
    }))


def _audit_app(db: Session, user: User, action: str, app: RegisteredApp, **extra: str) -> None:
    db.add(AuditEvent(
        tenant_id=None, actor_user_id=user.id, action=action,
        details={'app_id': str(app.id), 'app_key': app.app_key, 'app_name': app.name, **extra},
    ))


def _ensure_unique(db: Session, name: str, app_key: str | None = None, exclude_id: UUID | None = None) -> None:
    if app_key is not None and db.scalar(select(RegisteredApp.id).where(RegisteredApp.app_key == app_key)) is not None:
        raise ApiError(409, 'app.key_taken', '应用标识已被使用')
    statement = select(RegisteredApp.id).where(func.lower(RegisteredApp.name) == name.lower())
    if exclude_id is not None:
        statement = statement.where(RegisteredApp.id != exclude_id)
    if db.scalar(statement) is not None:
        raise ApiError(409, 'app.name_taken', '应用名称已被使用')


def stage_app_registration(db: Session, user: User, app_key: str, name: str, description: str = '',
                           release_version: str | None = None) -> RegisteredApp:
    """Register and audit an app in the caller's transaction."""
    app = RegisteredApp(
        app_key=app_key, name=name, description=description, status='active', release_version=release_version,
        created_by=user.id, updated_by=user.display_name[:64],
    )
    db.add(app)
    db.flush()
    _audit_app(db, user, 'app.created', app)
    return app


# -- app entries ------------------------------------------------------------------------------------


@router.get('/platform/apps', response_model=Page[AppResponse])
def list_apps(
    status: str | None = Query(default=None, pattern='^(active|offline)$'),
    pagination: Pagination = Depends(get_pagination),
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[AppResponse]:
    statement = select(RegisteredApp)
    if status:
        statement = statement.where(RegisteredApp.status == status)
    statement = statement.order_by(RegisteredApp.created_at.desc(), RegisteredApp.id)
    items, total = paginate(db, statement, pagination)
    return Page[AppResponse](items=items, total=total, limit=pagination.limit, offset=pagination.offset)


@router.post('/platform/apps', status_code=201, response_model=AppResponse)
def create_app(
    payload: AppCreateRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> RegisteredApp:
    name = normalize_name(payload.name, 80)
    _ensure_unique(db, name, app_key=payload.app_key)
    try:
        app = stage_app_registration(db, user, payload.app_key, name, (payload.description or '').strip(), payload.release_version)
    except IntegrityError:
        db.rollback()
        _ensure_unique(db, name, app_key=payload.app_key)  # tells which rule was broken by the concurrent writer
        raise ApiError(409, 'app.key_taken', '应用标识已被使用') from None
    db.commit()
    return app


@router.get('/platform/apps/{app_id}', response_model=AppResponse)
def get_app(app_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)) -> RegisteredApp:
    return _get_app(db, app_id)


@router.put('/platform/apps/{app_id}', response_model=AppResponse)
def update_app(
    app_id: UUID,
    payload: AppUpdateRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> RegisteredApp:
    app = _get_app(db, app_id, lock=True)
    if app.status != 'active':
        raise ApiError(409, 'app.offline', '应用已下线，不能再编辑')
    check_row_version(app, payload.row_version, db)
    name = normalize_name(payload.name, 80)
    _ensure_unique(db, name, exclude_id=app.id)
    app.name, app.description = name, (payload.description or '').strip()
    if 'release_version' in payload.model_fields_set:
        app.release_version = payload.release_version
    app.row_version, app.updated_by = app.row_version + 1, user.display_name[:64]
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'app.name_taken', '应用名称已被使用') from None
    _audit_app(db, user, 'app.updated', app)
    db.commit()
    return app


@router.post('/platform/apps/{app_id}/offline', response_model=AppResponse)
def offline_app(
    app_id: UUID,
    payload: AppOfflineRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> RegisteredApp:
    """AC-BC02-3: revoke credentials and remove console access in the same transaction."""
    app = _get_app(db, app_id, lock=True)
    if app.status == 'offline':
        raise ApiError(409, 'app.already_offline', '应用已下线')
    now = utc_now()
    app.status, app.offlined_at, app.offlined_by = 'offline', now, user.id
    app.row_version, app.updated_by = app.row_version + 1, user.display_name[:64]
    standing = list(db.scalars(
        select(AppCredential).where(AppCredential.app_id == app.id, AppCredential.revoked_at.is_(None))
    ))
    per_tenant: dict[UUID, int] = {}
    for credential in standing:
        credential.revoked_at, credential.revoked_by, credential.revoke_reason = now, user.id, 'app_offline'
        per_tenant[credential.tenant_id] = per_tenant.get(credential.tenant_id, 0) + 1
    for tenant_id, count in per_tenant.items():
        db.add(AuditEvent(
            tenant_id=tenant_id, actor_user_id=user.id, action='app_credential.revoked',
            details={'app_id': str(app.id), 'app_key': app.app_key, 'reason': 'app_offline', 'count': str(count)},
        ))
    mounts = db.scalars(
        select(AppMount)
        .where(AppMount.app_id == app.id, AppMount.uninstalled_at.is_(None))
        .order_by(AppMount.id)
        .with_for_update()
    )
    for mount in mounts:
        mount.enabled = False
        mount.clear_binding()
        mount.uninstalled_at = now
        mount.row_version += 1
        mount.updated_by = user.display_name[:64]
        db.add(AuditEvent(
            tenant_id=mount.tenant_id, actor_user_id=user.id, action='app_mount.disabled',
            details={'app_id': str(app.id), 'app_key': app.app_key, 'reason': 'app_offline'},
        ))
    reason = (payload.reason or '').strip()
    _audit_app(db, user, 'app.offline', app, revoked_credentials=str(len(standing)), **({'reason': reason} if reason else {}))
    db.commit()
    return app


# -- credentials ------------------------------------------------------------------------------------


@router.get('/platform/apps/{app_id}/credentials', response_model=Page[CredentialResponse])
def list_credentials(
    app_id: UUID,
    tenant_id: UUID | None = None,
    channel_id: str | None = Query(default=None, max_length=64),
    pagination: Pagination = Depends(get_pagination),
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[CredentialResponse]:
    _get_app(db, app_id)
    statement = select(AppCredential).where(AppCredential.app_id == app_id)
    if tenant_id:
        statement = statement.where(AppCredential.tenant_id == tenant_id)
    if channel_id:
        statement = statement.where(AppCredential.channel_id == channel_id)
    statement = statement.order_by(AppCredential.created_at.desc(), AppCredential.id)
    items, total = paginate(db, statement, pagination)
    return Page[CredentialResponse](items=items, total=total, limit=pagination.limit, offset=pagination.offset)


def _new_credential(app: RegisteredApp, tenant_id: UUID, channel_id: str, name: str, user: User, days: int | None):
    plaintext, key_hash, masked = apps.generate_credential()
    credential = AppCredential(
        app_id=app.id, tenant_id=tenant_id, channel_id=channel_id, name=name, key_hash=key_hash, masked=masked,
        expires_at=utc_now() + timedelta(days=days) if days else None, created_by=user.id,
    )
    return credential, plaintext


def _issue_response(credential: AppCredential, plaintext: str) -> CredentialIssueResponse:
    return CredentialIssueResponse(**CredentialResponse.model_validate(credential).model_dump(), credential=plaintext)


@router.post('/platform/apps/{app_id}/credentials', status_code=201, response_model=CredentialIssueResponse)
def issue_credential(
    app_id: UUID,
    payload: CredentialIssueRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> CredentialIssueResponse:
    app = _get_app(db, app_id, lock=True)
    if app.status != 'active':
        raise ApiError(409, 'app.offline', '应用已下线，不能签发凭证')
    tenant = lock_tenant(db, payload.tenant_id)  # 404 when the tenant does not exist
    if tenant.status not in SERVING_STATUSES:
        raise ApiError(409, 'tenant_unavailable', '企业工作区当前不可用，不能签发凭证')
    name = (payload.name or '').strip()
    standing = db.scalar(select(AppCredential.id).where(
        AppCredential.app_id == app.id, AppCredential.tenant_id == tenant.id,
        AppCredential.channel_id == payload.channel_id,
        AppCredential.revoked_at.is_(None), AppCredential.superseded_at.is_(None),
    ))
    exists = ApiError(409, 'app_credential.exists', '该应用在此企业与渠道下已有凭证，请轮换或吊销后再签发')
    if standing is not None:
        raise exists
    credential, plaintext = _new_credential(app, tenant.id, payload.channel_id, name, user, payload.expires_in_days)
    db.add(credential)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise exists from None
    _audit_credential(
        db, user, 'app_credential.issued', credential, app,
        **({'expires_at': aware(credential.expires_at).isoformat()} if credential.expires_at else {}),
    )
    db.commit()
    return _issue_response(credential, plaintext)


@router.post('/platform/apps/{app_id}/credentials/{credential_id}/rotate', response_model=CredentialIssueResponse)
def rotate_credential(
    app_id: UUID,
    credential_id: UUID,
    payload: CredentialRotateRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> CredentialIssueResponse:
    """Issue a replacement with the same binding. The old credential is refused from this moment (PLAN 3.5, 055 A03): no grace period."""
    app = _get_app(db, app_id, lock=True)
    old = _get_credential(db, app_id, credential_id)
    lock_tenant(db, old.tenant_id)
    db.refresh(old)
    if app.status != 'active':
        raise ApiError(409, 'app.offline', '应用已下线，不能轮换凭证')
    if old.revoked_at is not None:
        raise ApiError(409, 'app_credential.revoked', '该凭证已吊销，不能轮换')
    if old.superseded_at is not None:
        raise ApiError(409, 'app_credential.superseded', '该凭证已被轮换')
    now = utc_now()
    old.superseded_at = now
    old.revoked_at, old.revoked_by, old.revoke_reason = now, user.id, 'rotated'
    db.flush()  # free the binding before the replacement takes it
    new, plaintext = _new_credential(app, old.tenant_id, old.channel_id, old.name, user, payload.expires_in_days)
    new.rotated_from_id = old.id
    db.add(new)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'app_credential.exists', '该凭证刚被其他操作更改，请刷新后重试') from None
    _audit_credential(
        db, user, 'app_credential.rotated', new, app,
        previous_credential_id=str(old.id),
    )
    db.commit()
    return _issue_response(new, plaintext)


@router.post('/platform/apps/{app_id}/credentials/{credential_id}/revoke', response_model=CredentialResponse)
def revoke_credential(
    app_id: UUID,
    credential_id: UUID,
    payload: CredentialRevokeRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> AppCredential:
    app = _get_app(db, app_id)
    credential = _get_credential(db, app_id, credential_id)
    lock_tenant(db, credential.tenant_id)
    db.refresh(credential)
    if credential.revoked_at is not None:
        raise ApiError(409, 'app_credential.already_revoked', '该凭证已吊销')
    reason = (payload.reason or '').strip()
    credential.revoked_at, credential.revoked_by = utc_now(), user.id
    credential.revoke_reason = reason or 'revoked'
    _audit_credential(db, user, 'app_credential.revoked', credential, app, **({'reason': reason} if reason else {}))
    db.commit()
    return credential


# -- per-call binding check (PLAN 3.5) --------------------------------------------------------------


@router.post('/app-calls/verify', response_model=AppCallVerifyResponse)
def verify_app_call(
    authorization: str | None = Header(default=None),
    app_id: str | None = Header(default=None, alias='X-App-ID'),
    tenant_id: str | None = Header(default=None, alias='X-App-Tenant-ID'),
    channel_id: str | None = Header(default=None, alias='X-App-Channel-ID'),
    db: Session = Depends(get_db),
) -> AppCallVerifyResponse:
    """Authenticated by the app credential alone (no session): the call must carry app, tenant and channel IDs that match."""
    credential = apps.authenticate_call(db, authorization, app_id, tenant_id, channel_id)
    return AppCallVerifyResponse(
        app_id=credential.app_id, tenant_id=credential.tenant_id, channel_id=credential.channel_id,
        credential_id=credential.id,
    )
