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
from beework.models.tenant_contacts import TenantContact
from beework.schemas.tenant_contacts import BillingContactInput, ContactInput, ContactVersion
from beework.schemas.tenant_profile import (
    PrimaryInvitation,
    PrimaryTransfer,
    ProfileResponse,
    ProfileUpdate,
)
from beework.tenant_lifecycle import record_lifecycle_audit
from beework.tenant_profiles import ensure_identity_editable, profile_of

router = APIRouter()


@router.get("/platform/tenant-identifiers")
def identifier_availability(slug: str = "", code: str = "", _: User = Depends(require_platform_admin),
                            db: Session = Depends(get_db)):
    from beework.models.tenant_profile import TenantProfile
    from beework.tenant_identifiers import validate_subdomain

    try:
        validate_subdomain(slug)
        slug_error = "该子域名已被占用" if db.scalar(select(Tenant.id).where(Tenant.slug == slug)) else None
    except ValueError as exc:
        slug_error = str(exc)
    import re

    code = code.strip().upper()
    code_error = "编码须为 2–24 位大写字母、数字或连字符" if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,22}[A-Z0-9]", code) else None
    if not code_error and db.scalar(select(TenantProfile.tenant_id).where(TenantProfile.code == code)):
        code_error = "该租户编码已被占用"
    return {"slug_available": slug_error is None, "slug_error": slug_error,
            "code_available": code_error is None, "code_error": code_error}


@router.get("/platform/tenants/{tenant_id}/overview")
def tenant_overview(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    from beework.api.platform_tenants import _tenant_response
    from beework.api.usage import get_usage
    from beework.portal_seat_service import assigned_count
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    if tenant.status == "provisioning":
        raise ApiError(409, "tenant.provision_busy", "租户正在开通")
    profile = profile_of(db, tenant)
    summary = get_usage(membership=Membership(tenant_id=tenant_id), db=db)
    from beework.models.runtime import Run

    run_counts = dict(db.execute(select(Run.status, func.count()).where(Run.tenant_id == tenant_id,
        Run.created_at >= datetime.now(UTC) - timedelta(days=7), Run.status.in_(("succeeded", "failed")))
        .group_by(Run.status)).all())
    finished = sum(run_counts.values())
    expires = profile.contract_end or (tenant.trial_ends_at.date() if tenant.trial_ends_at else None)
    if tenant.status == "trial":
        expires = tenant.trial_ends_at.date() if tenant.trial_ends_at else None
    days = (expires - datetime.now(UTC).date()).days if expires else None
    # PLT-044: <=7 days is high risk, <=30 is medium; absent expiry is unknown.
    risk = "unknown" if days is None else "high" if days <= 7 else "medium" if days <= 30 else "low"
    owner = db.get(User, profile.customer_success_id) if profile.customer_success_id else None
    history = list(db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id,
        AuditEvent.action == "tenant.status_changed").order_by(AuditEvent.created_at, AuditEvent.id)))
    return {"tenant": _tenant_response(db, tenant), "profile": _response(profile), "usage": summary,
            "customer_success_name": owner.display_name if owner else None,
            "visited_statuses": sorted({tenant.status, *(str(event.details.get(key)) for event in history for key in ("from", "to") if event.details.get(key))}),
            "health": {"renewal_risk": risk, "days_to_expiry": days,
                       "portal_assigned": assigned_count(db, tenant_id),
                       "error_rate_7d": run_counts.get("failed", 0) / finished if finished else None,
                       "finished_runs_7d": finished}, "billing_available": False}


@router.get("/platform/tenants/{tenant_id}/operation-history", response_model=Page[dict])
def tenant_operation_history(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db),
                             pagination: Pagination = Depends(get_pagination)):
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    rows, total = paginate(db, select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.created_at.desc(), AuditEvent.id), pagination)
    actors = {str(actor.id): actor.display_name for actor in db.scalars(select(User).where(User.id.in_([row.actor_user_id for row in rows if row.actor_user_id])))}
    from beework.models import AUDIT_ACTION_DESCRIPTIONS

    return Page(items=[{"id": str(row.id), "action": row.action, "label": AUDIT_ACTION_DESCRIPTIONS.get(row.action, row.action), "at": row.created_at, "details": row.details,
                        "actor_name": actors.get(str(row.actor_user_id)),
                        "actor_id": str(row.actor_user_id) if row.actor_user_id else None} for row in rows],
                total=total, limit=pagination.limit, offset=pagination.offset)


@router.post("/platform/tenants/{tenant_id}/contacts/{contact_id}/resend")
def resend_contact(tenant_id: UUID, contact_id: UUID, payload: ContactVersion,
                   user: User = Depends(require_platform_admin), _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    from beework.api.members import _send_invitation_mail
    tenant = lock_tenant(db, tenant_id)
    ensure_identity_editable(tenant)
    contact = db.scalar(select(TenantContact).where(TenantContact.id == contact_id, TenantContact.tenant_id == tenant_id))
    if contact is None:
        raise ApiError(404, "not_found", "未找到联系人")
    check_row_version(contact, payload.row_version, db)
    invitation = db.get(MemberInvitation, contact.invitation_id) if contact.invitation_id else None
    if invitation is None or invitation.tenant_id != tenant_id or invitation.status not in ("pending", "expired"):
        raise ApiError(409, "contact.not_resendable", "该联系人没有可重发的邀请")
    if invitation.email.strip().lower() != contact.email.strip().lower():
        raise ApiError(409, "contact.invitation_mismatch", "联系人邮箱与邀请不一致，请刷新并重新同步联系人")
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        enforce_quota(db, tenant_id, "seats", 1)
    token = secrets.token_urlsafe(32)
    invitation.token_hash = hashlib.sha256(token.encode()).hexdigest()
    invitation.expires_at = datetime.now(UTC) + timedelta(days=7)
    invitation.status = "pending"
    contact.row_version += 1
    _send_invitation_mail(db, tenant=tenant, inviter=user, to=invitation.email,
        invitation_url=f"{settings.app_origin}/invite?token={token}", expires_at=invitation.expires_at)
    _bump_contact_profile(db, tenant, user)
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.contact_resent", details={"contact_id": str(contact.id)})
    db.commit()
    return {"id": str(contact.id)}


@router.delete("/platform/tenants/{tenant_id}/contacts/{contact_id}")
def remove_contact(tenant_id: UUID, contact_id: UUID, payload: ContactVersion,
                   user: User = Depends(require_platform_admin), _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant = lock_tenant(db, tenant_id)
    ensure_identity_editable(tenant)
    contact = db.scalar(select(TenantContact).where(TenantContact.id == contact_id, TenantContact.tenant_id == tenant_id))
    if contact is None:
        raise ApiError(404, "not_found", "未找到联系人")
    check_row_version(contact, payload.row_version, db)
    invitation = db.get(MemberInvitation, contact.invitation_id) if contact.invitation_id else None
    profile = profile_of(db, tenant)
    if invitation and invitation.id != profile.primary_invitation_id and invitation.tenant_id == tenant_id and invitation.status in ("pending", "expired"):
        invitation.status = "revoked"
    _release_billing_member(db, tenant, profile, contact, user)
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.contact_removed", details={"contact_id": str(contact.id), "duty": contact.duty})
    db.delete(contact)
    _bump_contact_profile(db, tenant, user)
    db.commit()
    return {"removed": True}


@router.get("/platform/tenants/{tenant_id}/contacts")
def list_contacts(tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    rows = db.scalars(select(TenantContact).where(TenantContact.tenant_id == tenant_id).order_by(TenantContact.duty, TenantContact.email))
    result = []
    for row in rows:
        member = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == row.user_id)) if row.user_id else None
        invitation = db.get(MemberInvitation, row.invitation_id) if row.invitation_id else None
        status = member.status if member else invitation.status if invitation else "unavailable"
        if invitation and status == "pending":
            expires = invitation.expires_at
            if expires.replace(tzinfo=expires.tzinfo or UTC) <= datetime.now(UTC):
                status = "expired"
        result.append({"id": str(row.id), "name": row.name, "email": row.email, "duty": row.duty,
                       "status": status, "row_version": row.row_version})
    return result


@router.post("/platform/tenants/{tenant_id}/contacts", status_code=201)
def create_contact(tenant_id: UUID, payload: ContactInput, user: User = Depends(require_platform_admin),
                   _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant = lock_tenant(db, tenant_id)
    ensure_identity_editable(tenant)
    row = _create_contact(db, tenant, payload, user)
    _bump_contact_profile(db, tenant, user)
    db.commit()
    return {"id": str(row.id)}


def _create_contact(db, tenant, payload, user):
    from beework.api.members import _send_invitation_mail

    tenant_id = tenant.id
    email = str(payload.email).strip().lower()
    existing_user = db.scalar(select(User).where(func.lower(User.email) == email))
    if existing_user and not existing_user.is_active:
        raise ApiError(409, "contact.account_inactive", "该账号已停用，请先恢复账号")
    if not payload.name.strip():
        raise ApiError(422, "contact.invalid_name", "请填写联系人姓名")
    if db.scalar(select(TenantContact.id).where(TenantContact.tenant_id == tenant_id, TenantContact.email == email, TenantContact.duty == payload.duty)):
        raise ApiError(409, "contact.exists", "该联系人身份已存在")
    member = db.scalar(select(Membership).join(User, User.id == Membership.user_id).where(Membership.tenant_id == tenant_id, func.lower(User.email) == email, User.is_active.is_(True)))
    row = TenantContact(tenant_id=tenant_id, name=payload.name.strip(), email=email, duty=payload.duty)
    if member:
        if member.status != "active":
            raise ApiError(409, "contact.member_inactive", "请先恢复该成员")
        if payload.duty == "security" and member.role != "tenant_admin":
            raise ApiError(409, "contact.admin_required", "请先将该成员调整为租户管理员")
        row.user_id = member.user_id
    else:
        if db.scalar(select(MemberInvitation.id).where(MemberInvitation.tenant_id == tenant_id, func.lower(MemberInvitation.email) == email, MemberInvitation.status.in_(("pending", "expired")))):
            raise ApiError(409, "contact.invitation_exists", "该邮箱已有邀请，请先处理该邀请")
        enforce_quota(db, tenant_id, "seats", 1)
        root = db.scalar(select(Organization).where(Organization.tenant_id == tenant_id, Organization.parent_id.is_(None)))
        if root is None:
            raise ApiError(409, "tenant.root_missing", "未找到根组织")
        token = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(days=7)
        invitation = MemberInvitation(tenant_id=tenant_id, email=email, invitee_name=row.name,
            role="tenant_admin" if payload.duty == "security" else "billing_admin", organization_id=root.id,
            token_hash=hashlib.sha256(token.encode()).hexdigest(), status="pending", invited_by=user.id, expires_at=expires)
        db.add(invitation)
        db.flush()
        row.invitation_id = invitation.id
        _send_invitation_mail(db, tenant=tenant, inviter=user, to=email,
            invitation_url=f"{settings.app_origin}/invite?token={token}", expires_at=expires)
    db.add(row)
    db.flush()
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.contact_created", details={"contact_id": str(row.id), "duty": row.duty})
    return row


def _bump_contact_profile(db, tenant, user):
    profile = profile_of(db, tenant)
    db.add(profile)
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]


def _release_billing_member(db, tenant, profile, contact, actor, keep_email=None):
    """Remove only the dedicated billing membership; preserve shared users and broader roles."""
    if contact.duty != "billing" or not contact.user_id or contact.email == keep_email or contact.user_id == profile.primary_user_id:
        return
    if db.scalar(select(TenantContact.id).where(TenantContact.tenant_id == tenant.id,
            TenantContact.user_id == contact.user_id, TenantContact.id != contact.id)):
        return
    member = db.scalar(select(Membership).where(Membership.tenant_id == tenant.id,
        Membership.user_id == contact.user_id, Membership.role == "billing_admin"))
    if member:
        from beework.api_keys import revoke_keys_of_user

        revoke_keys_of_user(db, tenant.id, member.user_id, "member_removed")
        record_lifecycle_audit(db, actor_id=actor.id, tenant=tenant, action="membership.removed",
            details={"target_user_id": str(member.user_id), "email": contact.email, "reason": "移除账单管理员职责"})
        db.delete(member)


@router.put("/platform/tenants/{tenant_id}/billing-contact")
def set_billing_contact(tenant_id: UUID, payload: BillingContactInput, user: User = Depends(require_platform_admin),
                        _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    tenant, profile = _writable(db, tenant_id)
    check_row_version(profile, payload.row_version, db)
    primary = db.get(User, profile.primary_user_id) if profile.primary_user_id else None
    pending = db.get(MemberInvitation, profile.primary_invitation_id) if profile.primary_invitation_id else None
    if payload.same_primary:
        if not primary and not pending:
            raise ApiError(409, "contact.primary_missing", "请先设置主管理员")
        email, name = (primary.email, primary.display_name) if primary else (pending.email, pending.invitee_name)
    else:
        if not payload.email or not payload.name.strip():
            raise ApiError(422, "contact.invalid", "请填写账单管理员姓名与邮箱")
        email, name = str(payload.email).lower(), payload.name.strip()
    for row in list(db.scalars(select(TenantContact).where(TenantContact.tenant_id == tenant_id, TenantContact.duty == "billing"))):
        invitation = db.get(MemberInvitation, row.invitation_id) if row.invitation_id else None
        if invitation and invitation.status in ("pending", "expired") and invitation.id != profile.primary_invitation_id:
            invitation.status = "revoked"
        _release_billing_member(db, tenant, profile, row, user, keep_email=email)
        db.delete(row)
    db.flush()
    if payload.same_primary:
        db.add(TenantContact(tenant_id=tenant_id, email=email, name=name, duty="billing",
                            user_id=profile.primary_user_id,
                            invitation_id=None if primary else profile.primary_invitation_id))
    else:
        _create_contact(db, tenant, ContactInput(name=name, email=email, duty="billing"), user)
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.contact_created",
                           details={"duty": "billing", "same_primary": str(payload.same_primary).lower()})
    db.commit()
    return {"saved": True}


@router.get("/platform/customer-success-candidates", response_model=Page[dict])
def customer_success_candidates(_: User = Depends(require_platform_admin), db: Session = Depends(get_db),
                                pagination: Pagination = Depends(get_pagination)):
    rows, total = paginate(db, select(User).where(User.is_platform_admin.is_(True), User.is_active.is_(True))
                           .order_by(User.display_name, User.id), pagination)
    return Page(items=[{"id": str(row.id), "name": row.display_name, "email": row.email} for row in rows],
                total=total, limit=pagination.limit, offset=pagination.offset)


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
    if profile.primary_invitation_id and not profile.primary_user_id:
        previous_invitation = db.get(MemberInvitation, profile.primary_invitation_id)
        if previous_invitation and previous_invitation.email != email:
            profile.admin_phone = ""
        for contact in db.scalars(select(TenantContact).where(TenantContact.tenant_id == tenant_id,
                TenantContact.duty == "billing", TenantContact.invitation_id == profile.primary_invitation_id)):
            duplicate = db.scalar(select(TenantContact).where(TenantContact.tenant_id == tenant_id,
                TenantContact.duty == "billing", TenantContact.email == email, TenantContact.id != contact.id))
            if duplicate:
                db.delete(contact)
                contact = duplicate
            contact.user_id = None
            contact.invitation_id, contact.name, contact.email = invitation.id, payload.name.strip(), email
            contact.row_version += 1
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
    from beework.tenant_contact_setup import transfer_primary_billing_contact

    transfer_primary_billing_contact(db, profile, db.get(User, payload.user_id))
    profile.primary_user_id, profile.primary_invitation_id = payload.user_id, None
    profile.row_version += 1
    profile.updated_by = user.display_name[:64]
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.primary_transferred",
                           details={"from": previous, "to": str(payload.user_id)})
    db.commit()
    return _response(profile)
