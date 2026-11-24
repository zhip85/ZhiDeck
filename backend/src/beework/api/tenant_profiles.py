import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from beework.api.common import lock_tenant
from beework.api.conventions import (
    Page,
    Pagination,
    check_row_version,
    get_pagination,
    paginate,
    require_platform_admin,
)
from beework.auth import require_csrf
from beework.config import settings
from beework.db import get_db
from beework.entitlements import enforce_quota
from beework.errors import ApiError
from beework.mail import normalize_locale
from beework.models import AuditEvent, MemberInvitation, Membership, Organization, Tenant, User
from beework.schemas.tenant_profile import (
    PrimaryInvitation,
    PrimaryTransfer,
    ProfileResponse,
    ProfileUpdate,
)
from beework.tenant_lifecycle import record_lifecycle_audit
from beework.tenant_profiles import ensure_identity_editable, profile_of

router = APIRouter()


@router.post("/platform/tenants/{tenant_id}/migration-request")
def request_migration(tenant_id: UUID, user: User = Depends(require_platform_admin),
                      _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant = lock_tenant(db, tenant_id)
    ensure_identity_editable(tenant)
    existing = db.scalar(select(AuditEvent.id).where(
        AuditEvent.tenant_id == tenant_id, AuditEvent.action == "tenant.migration_requested",
    ).limit(1))
    if existing is None:
        record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.migration_requested",
                               details={"reason": "需制定迁移计划与停机窗口", "status": "pending"})
        db.commit()
    return {"requested": True}


@router.get("/platform/tenants/{tenant_id}/migration-request")
def get_migration_request(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    existing = db.scalar(select(AuditEvent.id).where(
        AuditEvent.tenant_id == tenant_id, AuditEvent.action == "tenant.migration_requested",
    ).limit(1))
    return {"requested": existing is not None}


@router.get("/platform/tenants/{tenant_id}/primary-admin/candidates", response_model=Page[dict])
def primary_candidates(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db),
                       pagination: Pagination = Depends(get_pagination)):
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    rows, total = paginate(db, select(User).join(Membership, Membership.user_id == User.id).where(
        Membership.tenant_id == tenant_id, Membership.role == "tenant_admin", Membership.status == "active", User.is_active.is_(True),
    ).order_by(User.display_name, User.id), pagination)
    return Page(items=[{"id": str(row.id), "name": row.display_name, "email": row.email} for row in rows],
                total=total, limit=pagination.limit, offset=pagination.offset)


def _response(profile) -> ProfileResponse:
    return ProfileResponse.model_validate(profile, from_attributes=True)


def _writable(db: Session, tenant_id: UUID):
    tenant = lock_tenant(db, tenant_id)
    ensure_identity_editable(tenant)
    profile = profile_of(db, tenant)
    db.add(profile)
    return tenant, profile


@router.get("/platform/tenants/{tenant_id}/profile", response_model=ProfileResponse)
def get_profile(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    return _response(profile_of(db, tenant))


@router.patch("/platform/tenants/{tenant_id}/profile", response_model=ProfileResponse)
def update_profile(tenant_id: UUID, payload: ProfileUpdate, user: User = Depends(require_platform_admin),
                   _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant, profile = _writable(db, tenant_id)
    check_row_version(profile, payload.row_version, db)
    if payload.customer_success_id:
        owner = db.get(User, payload.customer_success_id)
        if owner is None or not owner.is_active or not owner.is_platform_admin:
            raise ApiError(422, "tenant.invalid_owner", "客户成功负责人必须是启用的平台管理员")
    changes = payload.model_dump(exclude={"row_version"}, exclude_unset=True)
    if any(key in changes and changes[key] != getattr(profile, key) for key in ("contract_start", "contract_end")):
        raise ApiError(409, "tenant.contract_locked", "合同期限请在订阅与权益中管理")
    for key, value in changes.items():
        setattr(profile, key, value)
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.profile_updated", details={"code": profile.code})
    db.commit()
    return _response(profile)


@router.post("/platform/tenants/{tenant_id}/primary-admin/invitation", response_model=ProfileResponse)
def invite_primary(tenant_id: UUID, payload: PrimaryInvitation, user: User = Depends(require_platform_admin),
                   _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    from beework.api.platform_tenants import _send_admin_invitation_mail

    tenant, profile = _writable(db, tenant_id)
    check_row_version(profile, payload.row_version, db)
    email = str(payload.email).strip().lower()
    if db.scalar(select(Membership.id).join(User, User.id == Membership.user_id).where(
        Membership.tenant_id == tenant_id, func.lower(User.email) == email,
    )):
        raise ApiError(409, "tenant.use_transfer", "该账号已经是本租户成员，请使用管理员转交")
    root = db.scalar(select(Organization).where(Organization.tenant_id == tenant_id, Organization.parent_id.is_(None)))
    if root is None:
        raise ApiError(409, "tenant.root_missing", "未找到根组织，请联系平台修复")
    superseded = list(db.scalars(select(MemberInvitation).where(
        MemberInvitation.tenant_id == tenant_id,
        MemberInvitation.status.in_(("pending", "expired")),
        or_(MemberInvitation.id == profile.primary_invitation_id, func.lower(MemberInvitation.email) == email),
    )))
    for old in superseded:
        old.status = "revoked"
    db.flush()
    enforce_quota(db, tenant_id, "seats", 1)
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=7)
    invitation = MemberInvitation(tenant_id=tenant_id, email=email, invitee_name=payload.name.strip(), role="tenant_admin",
                                  organization_id=root.id, status="pending", invited_by=user.id, expires_at=expires,
                                  token_hash=hashlib.sha256(token.encode()).hexdigest())
    db.add(invitation)
    db.flush()
    profile.primary_invitation_id = invitation.id
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]
    _send_admin_invitation_mail(db, tenant=tenant, to=email, admin_name=payload.name.strip(),
                                invitation_url=f"{settings.app_origin}/invite?token={token}", expires_at=expires,
                                locale=normalize_locale(user.locale))
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.primary_invited",
                           details={"invitation_id": str(invitation.id), "superseded_invitation_ids": [str(old.id) for old in superseded]})
    db.commit()
    return _response(profile)


@router.post("/platform/tenants/{tenant_id}/primary-admin/transfer", response_model=ProfileResponse)
def transfer_primary(tenant_id: UUID, payload: PrimaryTransfer, user: User = Depends(require_platform_admin),
                     _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant, profile = _writable(db, tenant_id)
    check_row_version(profile, payload.row_version, db)
    target = db.scalar(select(Membership).join(User, User.id == Membership.user_id).where(
        Membership.tenant_id == tenant_id, Membership.user_id == payload.user_id,
        Membership.role == "tenant_admin", Membership.status == "active", User.is_active.is_(True),
    ))
    if target is None:
        raise ApiError(404, "not_found", "未找到本租户启用的管理员")
    if profile.primary_invitation_id:
        pending = db.get(MemberInvitation, profile.primary_invitation_id)
        if pending is not None and pending.status in ("pending", "expired"):
            pending.status = "revoked"
    previous = str(profile.primary_user_id or "")
    profile.primary_user_id, profile.primary_invitation_id = payload.user_id, None
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.primary_transferred",
                           details={"from": previous, "to": str(payload.user_id)})
    db.commit()
    return _response(profile)
