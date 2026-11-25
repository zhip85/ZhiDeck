import hashlib
import secrets
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework.api.common import lock_tenant
from beework.api.conventions import (
    ApiError,
    Page,
    Pagination,
    check_row_version,
    get_pagination,
    paginate,
    require_platform_admin,
)
from beework.auth import (
    require_csrf,
)
from beework.config import settings
from beework.db import get_db
from beework.entitlements import (
    PLAN_DEFAULTS,
    change_subscription,
    create_subscription,
    get_subscription,
    portal_grant,
    portal_grant_of,
    seat_usage,
)
from beework.gateway_sync import request_environment_sync
from beework.glossary import ensure_industry
from beework.governance.tenant_glossary import preset_for_tenant
from beework.mail import MailRateLimited, mask_email, normalize_locale, send_mail
from beework.models import (
    AuditEvent,
    AuthSession,
    MemberInvitation,
    Membership,
    Organization,
    PlatformOperationRequest,
    Tenant,
    TenantModelEnvironment,
    User,
)
from beework.models.tenant_profile import TenantProfile
from beework.models.tenant_provisioning import TenantProvisioning
from beework.schemas import (
    CreateTenantRequest,
    PlatformOperationResponse,
    PlatformOverviewResponse,
    PlatformTenantResponse,
    ReviewPlatformOperationRequest,
    TenantLifecycleActionOption,
    TenantLifecycleRequest,
    TenantLifecycleResponse,
    UpdateTenantRequest,
)
from beework.security import (
    hash_password,
)
from beework.tenant_identifiers import validate_subdomain
from beework.tenant_lifecycle import (
    DATA_NOT_PURGED_NOTE,
    LIFECYCLE_ACTIONS,
    REVIEW_TIMEOUT,
    apply_transition,
    as_utc,
    lifecycle_action,
    record_lifecycle_audit,
    review_required,
)
from beework.tenant_profiles import initialize_profile, profile_of
from beework.worker.queue import enqueue

router = APIRouter()

ADMIN_INVITATION_TTL_DAYS = 7


def _send_admin_invitation_mail(
    db: Session,
    *,
    tenant: Tenant,
    to: str,
    admin_name: str | None,
    invitation_url: str,
    expires_at: datetime,
    locale: str,
) -> None:
    """PLT-022 / T-008b: one template and one context shape for the first send and every resend."""
    try:
        send_mail(
            db,
            tenant_id=tenant.id,
            to=to,
            template="tenant_admin_invitation",
            context={
                "tenant_name": tenant.name,
                "admin_name": admin_name or to.split("@", 1)[0],
                "invitation_url": invitation_url,
                "expires_at": expires_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            },
            locale=locale,
        )
    except MailRateLimited as exc:
        raise ApiError(429, "mail.rate_limited", "邀请邮件发送过于频繁，请一分钟后再试") from exc


def _latest_admin_invitations(db: Session, tenant_ids: list[UUID]) -> dict[UUID, MemberInvitation]:
    """Newest provisioning invitation per tenant, in one query for the whole list."""
    if not tenant_ids:
        return {}
    latest: dict[UUID, MemberInvitation] = {}
    rows = db.scalars(
        select(MemberInvitation)
        .where(
            MemberInvitation.tenant_id.in_(tenant_ids),
            MemberInvitation.role == "tenant_admin",
        )
        .order_by(MemberInvitation.created_at.desc(), MemberInvitation.id)
    )
    for invitation in rows:
        latest.setdefault(invitation.tenant_id, invitation)
    return latest


def _invitation_status(invitation: MemberInvitation | None) -> str | None:
    """A pending invitation past its expiry reads as expired; other stored states are kept."""
    if invitation is None:
        return None
    if invitation.status != "pending":
        return invitation.status
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return "expired" if expires_at <= datetime.now(UTC) else "pending"


@router.post(
    "/platform/tenants",
    response_model=PlatformTenantResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant(
    payload: CreateTenantRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformTenantResponse:
    existing = db.scalar(select(Tenant).where(Tenant.slug == payload.slug))
    if existing:
        raise HTTPException(status_code=409, detail="企业标识已被使用")
    admin_email = str(payload.admin_email).strip().lower()
    tenant_admin = db.scalar(select(User).where(User.email == admin_email))
    if tenant_admin:
        raise HTTPException(status_code=409, detail="企业管理员邮箱已注册，请使用其他邮箱")
    tenant = Tenant(
        name=payload.name,
        slug=payload.slug,
        seat_limit=payload.seat_limit,
        plan=payload.plan,
        region=payload.region,
        timezone=payload.timezone,
        industry=ensure_industry(db, payload.industry),
    )
    if payload.provisioning == "trial":
        started = datetime.now(UTC)
        tenant.status = "trial"
        trial_start = datetime.combine(payload.trial_start, time.min, UTC) if payload.trial_start else started
        tenant.trial_ends_at = trial_start + timedelta(days=payload.trial_days)
        tenant.status_changed_at = started
    db.add(tenant)
    db.flush()
    try:
        profile = initialize_profile(db, tenant, payload.model_dump())
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "tenant.identity_taken", "企业标识或租户编码已被使用") from None
    preset_for_tenant(db, tenant)  # SET-061: a new tenant inherits the glossaries of its industry
    root_organization = Organization(tenant_id=tenant.id, name=tenant.name)
    db.add(root_organization)
    db.flush()
    initial_subscription = create_subscription(
        db, tenant, seats=payload.seat_limit,
        portal_mode=payload.portal_mode, portal_seats=payload.portal_seats, portal_overage=payload.portal_overage,
    )
    from beework.tenant_addons import apply_addons

    apply_addons(db, initial_subscription, payload.addons)
    initial_subscription.renews_at = datetime.combine(profile.contract_end, time.max, UTC) if profile.contract_end else tenant.trial_ends_at
    invitation_id: str | None = None
    if payload.send_admin_invitation:
        # PLT-022 / T-008: no password is set here; the admin picks one when accepting the invitation mail.
        invitation_token = secrets.token_urlsafe(32)
        invitation_expires = datetime.now(UTC) + timedelta(days=ADMIN_INVITATION_TTL_DAYS)
        admin_invitation = MemberInvitation(
            tenant_id=tenant.id,
            email=admin_email,
            invitee_name=payload.admin_name,
            role="tenant_admin",
            organization_id=root_organization.id,
            token_hash=hashlib.sha256(invitation_token.encode()).hexdigest(),
            status="pending",
            invited_by=user.id,
            expires_at=invitation_expires,
        )
        db.add(admin_invitation)
        db.flush()
        invitation_id = str(admin_invitation.id)
        profile.primary_invitation_id = admin_invitation.id
        invitation_url = f"{settings.app_origin}/invite?token={invitation_token}"
        _send_admin_invitation_mail(
            db,
            tenant=tenant,
            to=admin_email,
            admin_name=payload.admin_name,
            invitation_url=invitation_url,
            expires_at=invitation_expires,
            locale=normalize_locale(user.locale),
        )
        db.add(
            AuditEvent(
                tenant_id=tenant.id,
                actor_user_id=user.id,
                action="tenant.created",
                details={
                    "slug": tenant.slug,
                    "tenant_admin_invitation_id": invitation_id,
                    "tenant_admin_email": admin_email,
                },
            )
        )
    else:
        tenant_admin = User(
            email=admin_email,
            display_name=payload.admin_name,
            password_hash=hash_password(str(payload.admin_password)),
            is_platform_admin=False,
        )
        db.add(tenant_admin)
        db.flush()
        profile.primary_user_id = tenant_admin.id
        db.add(
            Membership(
                tenant_id=tenant.id,
                user_id=tenant_admin.id,
                organization_id=root_organization.id,
                role="tenant_admin",
            )
        )
        db.add(
            AuditEvent(
                tenant_id=tenant.id,
                actor_user_id=user.id,
                action="tenant.created",
                details={
                    "slug": tenant.slug,
                    "tenant_admin_user_id": str(tenant_admin.id),
                    "tenant_admin_email": tenant_admin.email,
                },
            )
        )
    db.add(
        AuditEvent(
            tenant_id=None,
            actor_user_id=user.id,
            action="tenant.created",
            details={
                "target_tenant_id": str(tenant.id),
                "tenant_name": tenant.name,
                "slug": tenant.slug,
                "plan": tenant.plan,
                "region": tenant.region,
                "provisioning": payload.provisioning,
                **({"admin_invited": True} if payload.send_admin_invitation else {}),
                **({"trial_days": str(payload.trial_days)} if payload.provisioning == "trial" else {}),
            },
        )
    )
    from beework.tenant_contact_setup import initialize_billing_contact

    initialize_billing_contact(db, tenant, profile, payload.model_dump(), user.id)
    if payload.requested_isolation != "shared":
        record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.migration_requested",
            details={"reason": "需制定迁移计划与停机窗口", "status": "pending",
                     "requested_isolation": payload.requested_isolation, "actual_isolation": "shared"})
    db.commit()
    db.refresh(tenant)
    return _tenant_response(db, tenant)


@router.patch("/platform/tenants/{tenant_id}", response_model=PlatformTenantResponse)
def update_tenant(
    tenant_id: UUID,
    payload: UpdateTenantRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformTenantResponse:
    """Edit name, plan and seat limit directly (no review). A plan or seat change writes a new subscription snapshot."""
    tenant = lock_tenant(db, tenant_id)
    if tenant.status == "provisioning":
        raise ApiError(409, "tenant.provision_busy", "租户正在开通，请等待开通完成后再编辑")
    if tenant.status == "deleted":
        raise HTTPException(status_code=409, detail="已删除的企业不能编辑")
    profile = profile_of(db, tenant)
    if ((payload.code is not None and payload.code != profile.code)
        or (payload.provisioning is not None and payload.provisioning != profile.opening)
        or (payload.isolation is not None and payload.isolation != "shared")
        or (payload.region is not None and payload.region != tenant.region)):
        raise ApiError(409, "tenant.identity_locked", "租户编码、开通方式、区域与隔离等级已锁定；区域或隔离变更请申请迁移")
    db.add(profile)  # legacy workspaces acquire a stable identity before editable fields such as the subdomain change
    changes: dict[str, str] = {}
    if payload.profile:
        from beework.tenant_profiles import ensure_identity_editable

        ensure_identity_editable(tenant)
        check_row_version(profile, payload.profile.row_version, db)
        values = payload.profile.model_dump(exclude={"row_version"}, exclude_unset=True)
        if any(key in values and values[key] != getattr(profile, key) for key in ("contract_start", "contract_end")):
            raise ApiError(409, "tenant.contract_locked", "合同期限请在订阅与权益中管理")
        if payload.profile.customer_success_id:
            owner = db.get(User, payload.profile.customer_success_id)
            if owner is None or not owner.is_active or not owner.is_platform_admin:
                raise ApiError(422, "tenant.invalid_owner", "客户成功负责人必须是启用的平台管理员")
        for key, value in values.items():
            if getattr(profile, key) != value:
                changes[key] = f"{getattr(profile, key)} → {value}"
                setattr(profile, key, value)
        profile.row_version += 1
        profile.updated_by = user.display_name[:64]
    region_changed = False
    timezone_changed = False
    if payload.name is not None and payload.name != tenant.name:
        changes["name"] = f"{tenant.name} → {payload.name}"
        # The root organization carries the company name (it is what the tenant side shows): keep it in step.
        root = db.scalar(
            select(Organization).where(
                Organization.tenant_id == tenant.id, Organization.parent_id.is_(None), Organization.name == tenant.name
            )
        )
        if root is not None:
            root.name = payload.name
        tenant.name = payload.name
    if payload.slug is not None and payload.slug != tenant.slug:
        try:
            validate_subdomain(payload.slug)
        except ValueError as exc:
            raise ApiError(422, "tenant.invalid_subdomain", str(exc)) from None
        if db.scalar(select(Tenant.id).where(Tenant.slug == payload.slug, Tenant.id != tenant.id)):
            raise HTTPException(status_code=409, detail="企业标识已被使用")
        changes["slug"] = f"{tenant.slug} → {payload.slug}"
        tenant.slug = payload.slug
    if payload.industry is not None and payload.industry != tenant.industry:
        changes["industry"] = f"{tenant.industry} → {payload.industry}"
        tenant.industry = ensure_industry(db, payload.industry)
    if payload.region is not None and payload.region != tenant.region:
        changes["region"] = f"{tenant.region} → {payload.region}"
        tenant.region = payload.region
        region_changed = True
    if payload.timezone is not None and payload.timezone != tenant.timezone:
        changes["timezone"] = f"{tenant.timezone} → {payload.timezone}"
        tenant.timezone = payload.timezone
        timezone_changed = True
    if payload.trial_ends_at is not None:
        if tenant.status != "trial":
            raise HTTPException(status_code=409, detail="只有试用中的企业可以修改试用到期时间")
        if as_utc(payload.trial_ends_at) != (as_utc(tenant.trial_ends_at) if tenant.trial_ends_at else None):
            changes["trial_ends_at"] = f"{tenant.trial_ends_at} → {payload.trial_ends_at}"
            tenant.trial_ends_at = as_utc(payload.trial_ends_at)
            get_subscription(db, tenant.id).renews_at = tenant.trial_ends_at
    new_plan = payload.plan if payload.plan is not None else tenant.plan
    new_seats = payload.seat_limit if payload.seat_limit is not None else tenant.seat_limit
    portal_given = any(v is not None for v in (payload.portal_mode, payload.portal_seats, payload.portal_overage))
    if new_plan != tenant.plan or new_seats != tenant.seat_limit or portal_given:
        used = seat_usage(db, tenant.id)
        if new_seats < used:
            raise HTTPException(status_code=422, detail=f"席位上限不能低于已使用的席位（{used}）")
        old_plan, old_seats = tenant.plan, tenant.seat_limit
        old_portal = portal_grant(db, tenant.id)
        # Without an explicit seat limit a plan change takes the new plan's own seat quota.
        change_subscription(
            db, tenant, new_plan, seats=payload.seat_limit,
            renews_at=tenant.trial_ends_at if tenant.status == "trial" else get_subscription(db, tenant.id).renews_at,
            portal_mode=payload.portal_mode, portal_seats=payload.portal_seats, portal_overage=payload.portal_overage,
        )
        new_portal = portal_grant(db, tenant.id)
        if new_portal != old_portal:
            changes["portal"] = f"合同变更 · AI 门户：{old_portal.label()} → {new_portal.label()}"
        if new_plan != old_plan:
            changes["plan"] = f"{old_plan} → {new_plan}"
        if tenant.seat_limit != old_seats:
            changes["seat_limit"] = f"{old_seats} → {tenant.seat_limit}"
    if payload.admin_name or payload.admin_email or payload.admin_password:
        primary = db.get(User, profile.primary_user_id) if profile.primary_user_id else None
        if primary is None:
            raise ApiError(409, "tenant.primary_transfer_required", "当前没有有效主管理员，请通过新的管理员邀请完成身份验证")
        if payload.admin_email and str(payload.admin_email).lower().strip() != primary.email:
            raise ApiError(409, "tenant.primary_transfer_required", "修改主管理员邮箱必须通过转交或新的管理员邀请验证")
        found = db.execute(
            select(User, Membership)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == tenant.id, Membership.role == "tenant_admin", User.is_active.is_(True),
                   User.id == primary.id)
            .order_by(Membership.created_at)
            .limit(1)
        ).first()
        if found is None:
            raise HTTPException(status_code=409, detail="该企业还没有企业管理员（开通邀请尚未被接受），接受邀请后才能编辑管理员信息")
        admin, _admin_membership = found
        name_changes = bool(payload.admin_name) and payload.admin_name != admin.display_name
        shared_with = _shared_with(db, admin.id, tenant.id)
        if shared_with and (name_changes or payload.admin_password):
            raise ApiError(
                409, "tenant.admin_shared",
                f"管理员账号「{admin.email}」同时也是 {'、'.join(shared_with)} 的成员，直接修改会影响这些企业。"
                "请通过新的主管理员邀请完成身份验证与转交，原账号及其成员身份将保留。",
            )
        else:
            if name_changes:
                changes["admin_name"] = f"{admin.display_name} → {payload.admin_name}"
                admin.display_name = payload.admin_name
            if payload.admin_password:
                admin.password_hash = hash_password(payload.admin_password)
                db.query(AuthSession).filter(AuthSession.user_id == admin.id, AuthSession.revoked_at.is_(None)).update(
                    {"revoked_at": datetime.now(UTC)}, synchronize_session=False
                )
                changes["admin_password"] = "已重置"
    if changes:
        record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.updated", details=changes)
    if timezone_changed:
        enqueue(
            db,
            "dashboard.rebuild",
            {"tenant_id": str(tenant.id)},
            tenant_id=tenant.id,
            idempotency_key=f"dashboard.rebuild:{tenant.id}:{datetime.now(UTC).isoformat()}",
        )
    db.commit()
    db.refresh(tenant)
    if region_changed:
        # T-131: the models the tenant may call depend on its region (a China region needs filed models), so its gateway scope is re-cut.
        for config in db.scalars(select(TenantModelEnvironment).where(TenantModelEnvironment.tenant_id == tenant.id)).all():
            request_environment_sync(db, config)
    return _tenant_response(db, tenant)


@router.get("/platform/tenants", response_model=list[PlatformTenantResponse])
def list_platform_tenants(
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> list[PlatformTenantResponse]:
    tenants = list(db.scalars(select(Tenant).order_by(Tenant.created_at.desc())))
    invitations = _latest_admin_invitations(db, [tenant.id for tenant in tenants])
    return [_tenant_response(db, tenant, invitations) for tenant in tenants]


@router.get("/platform/tenant-directory", response_model=Page[PlatformTenantResponse])
def tenant_directory(sort: str = Query(default="created", pattern="^(created|expiry)$"),
                     user: User = Depends(require_platform_admin), db: Session = Depends(get_db),
                     pagination: Pagination = Depends(get_pagination)) -> Page[PlatformTenantResponse]:
    statement = select(Tenant)
    if sort == "expiry":
        statement = statement.outerjoin(TenantProfile, TenantProfile.tenant_id == Tenant.id).order_by(
            case((Tenant.status == "trial", func.date(Tenant.trial_ends_at)),
                 else_=func.coalesce(TenantProfile.contract_end, func.date(Tenant.trial_ends_at))).asc().nulls_last(), Tenant.id,
        )
    else:
        statement = statement.order_by(Tenant.created_at.desc(), Tenant.id)
    tenants, total = paginate(db, statement, pagination)
    invitations = _latest_admin_invitations(db, [tenant.id for tenant in tenants])
    return Page(items=[_tenant_response(db, tenant, invitations) for tenant in tenants], total=total,
                limit=pagination.limit, offset=pagination.offset)


@router.get("/platform/tenant-directory/status-counts")
def tenant_status_counts(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)) -> dict[str, int]:
    return dict(db.execute(select(Tenant.status, func.count()).group_by(Tenant.status)).all())


@router.get("/platform/tenants/{tenant_id}", response_model=PlatformTenantResponse)
def get_platform_tenant(tenant_id: UUID, user: User = Depends(require_platform_admin),
                        db: Session = Depends(get_db)) -> PlatformTenantResponse:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    return _tenant_response(db, tenant)


@router.post(
    "/platform/tenants/{tenant_id}/admin-invitations/{invitation_id}/resend",
    response_model=PlatformTenantResponse,
)
def resend_admin_invitation(
    tenant_id: UUID,
    invitation_id: UUID,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformTenantResponse:
    """T-008b / PLT-022: rotate the token of an expired (or still pending) provisioning
    invitation, extend it by 7 days and mail it again.  The old link stops working at once.
    """
    tenant = lock_tenant(db, tenant_id)
    if tenant.status == "deleted":
        raise ApiError(409, "tenant.deleted", "已删除的企业不能重发开通邀请")
    invitation = db.scalar(
        select(MemberInvitation)
        .where(
            MemberInvitation.id == invitation_id,
            MemberInvitation.tenant_id == tenant.id,
            MemberInvitation.role == "tenant_admin",
        )
        .with_for_update()
    )
    if invitation is None:
        raise ApiError(404, "not_found", "未找到开通邀请")
    if invitation.status not in {"pending", "expired"}:
        raise ApiError(409, "invitation.not_resendable", "该开通邀请已接受或已撤销，不能重发")
    if db.scalar(
        select(Membership.id).where(
            Membership.tenant_id == tenant.id, Membership.role == "tenant_admin"
        )
    ):
        raise ApiError(409, "invitation.not_resendable", "该企业已有企业管理员，不能重发开通邀请")
    token = secrets.token_urlsafe(32)
    invitation.token_hash = hashlib.sha256(token.encode()).hexdigest()
    invitation.status = "pending"
    invitation.expires_at = datetime.now(UTC) + timedelta(days=ADMIN_INVITATION_TTL_DAYS)
    invitation.invited_by = user.id
    _send_admin_invitation_mail(
        db,
        tenant=tenant,
        to=invitation.email,
        admin_name=invitation.invitee_name,
        invitation_url=f"{settings.app_origin}/invite?token={token}",
        expires_at=invitation.expires_at,
        locale=normalize_locale(user.locale),
    )
    details = {
        "target_tenant_id": str(tenant.id),
        "invitation_id": str(invitation.id),
        "email": mask_email(invitation.email),
    }
    # Platform actions on a tenant belong to both audit chains (architecture 3.3).
    db.add(AuditEvent(
        tenant_id=tenant.id, actor_user_id=user.id,
        action="tenant.admin_invitation_resent", details=details,
    ))
    db.add(AuditEvent(
        tenant_id=None, actor_user_id=user.id,
        action="tenant.admin_invitation_resent", details={**details, "tenant_name": tenant.name},
    ))
    db.commit()
    db.refresh(tenant)
    return _tenant_response(db, tenant)


@router.get("/platform/overview", response_model=PlatformOverviewResponse)
def get_platform_overview(
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> PlatformOverviewResponse:
    return PlatformOverviewResponse(
        tenant_count=db.scalar(select(func.count()).select_from(Tenant)) or 0,
        active_tenant_count=db.scalar(
            select(func.count()).select_from(Tenant).where(Tenant.status == "active")
        ) or 0,
        suspended_tenant_count=db.scalar(
            select(func.count()).select_from(Tenant).where(Tenant.status == "suspended")
        ) or 0,
        member_count=db.scalar(select(func.count()).select_from(Membership)) or 0,
        active_member_count=db.scalar(
            select(func.count())
            .select_from(Membership)
            .join(User, User.id == Membership.user_id)
            .join(Tenant, Tenant.id == Membership.tenant_id)
            .where(
                User.is_active.is_(True),
                Tenant.status == "active",
            )
        ) or 0,
        platform_admin_count=db.scalar(
            select(func.count()).select_from(User).where(
                User.is_platform_admin.is_(True),
                User.is_active.is_(True),
            )
        ) or 0,
    )


def _shared_with(db: Session, user_id: UUID, tenant_id: UUID) -> list[str]:
    """Names of the other workspaces this account also belongs to (empty when the account is only used here)."""
    return list(db.scalars(
        select(Tenant.name)
        .join(Membership, Membership.tenant_id == Tenant.id)
        .where(Membership.user_id == user_id, Membership.status == "active", Membership.tenant_id != tenant_id)
        .order_by(Tenant.name)
    ))


def _tenant_response(
    db: Session, tenant: Tenant, admin_invitations: dict[UUID, MemberInvitation] | None = None
) -> PlatformTenantResponse:
    invitations = (
        admin_invitations if admin_invitations is not None
        else _latest_admin_invitations(db, [tenant.id])
    )
    invitation = invitations.get(tenant.id)
    profile = db.get(TenantProfile, tenant.id)
    if profile is not None:
        invitation = db.get(MemberInvitation, profile.primary_invitation_id) if profile.primary_invitation_id else None
    state = _invitation_status(invitation)
    pending_invitation = invitation if state in {"pending", "expired"} else None
    member_count = db.scalar(
        select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant.id)
    ) or 0
    admin = db.execute(
        select(User.email, User.display_name, User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.tenant_id == tenant.id,
            Membership.role == "tenant_admin",
            User.is_active.is_(True),
            *([User.id == profile.primary_user_id] if profile and profile.primary_user_id else []),
        )
        .order_by(Membership.created_at)
        .limit(1)
    ).first()
    # Provisioning owns subscription creation; reading a half-created tenant must not bootstrap another snapshot.
    defaults = PLAN_DEFAULTS[tenant.plan]
    grant = portal_grant_of(defaults["entitlements"], defaults["quotas"], tenant.plan) if tenant.status == "provisioning" else portal_grant(db, tenant.id)
    return PlatformTenantResponse(
        code=profile.code if profile else tenant.slug.upper(),
        provisioning_id=db.scalar(select(TenantProvisioning.id).where(TenantProvisioning.tenant_id == tenant.id)) if tenant.status == "provisioning" else None,
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        status=tenant.status,
        seat_limit=tenant.seat_limit,
        plan=tenant.plan,
        region=tenant.region,
        timezone=tenant.timezone,
        industry=tenant.industry,
        member_count=member_count,
        portal_mode=grant.mode,
        portal_seats=grant.seats,
        portal_overage=grant.overage,
        admin_email=admin.email if admin else None,
        admin_name=admin.display_name if admin else None,
        admin_shared_with=_shared_with(db, admin.id, tenant.id) if admin else [],
        admin_invitation_id=pending_invitation.id if pending_invitation else None,
        admin_invitation_status=state if pending_invitation else None,
        admin_invitation_email=pending_invitation.email if pending_invitation else None,
        admin_invitation_name=pending_invitation.invitee_name if pending_invitation else None,
        admin_invitation_expires_at=pending_invitation.expires_at if pending_invitation else None,
        trial_ends_at=tenant.trial_ends_at,
        status_note=DATA_NOT_PURGED_NOTE if tenant.status == "deleted" else None,
        available_actions=[
            TenantLifecycleActionOption(
                action=key,
                label=action.label,
                to_status=action.to_status,
                requires_review=review_required(action),
            )
            for key, action in LIFECYCLE_ACTIONS.get(tenant.status, {}).items()
        ],
    )


def _operation_response(db: Session, request: PlatformOperationRequest) -> PlatformOperationResponse:
    tenant = db.get(Tenant, request.target_tenant_id)
    requester = db.get(User, request.requested_by)
    reviewer = db.get(User, request.reviewed_by) if request.reviewed_by else None
    action = LIFECYCLE_ACTIONS.get(request.from_status, {}).get(request.operation)
    return PlatformOperationResponse(
        id=request.id,
        operation=request.operation,
        operation_label=action.label if action else request.operation,
        target_tenant_id=request.target_tenant_id,
        target_tenant_name=tenant.name if tenant else "",
        from_status=request.from_status,
        to_status=request.to_status,
        reason=request.reason,
        status=request.status,
        requested_by_id=request.requested_by,
        requested_by_name=requester.display_name if requester else "",
        reviewed_by_name=reviewer.display_name if reviewer else None,
        review_comment=request.review_comment,
        created_at=request.created_at,
        expires_at=request.expires_at,
        reviewed_at=request.reviewed_at,
    )


def _expire_stale_operations(db: Session) -> None:
    now = datetime.now(UTC)
    for request in db.scalars(
        select(PlatformOperationRequest).where(PlatformOperationRequest.status == "pending")
    ):
        if as_utc(request.expires_at) <= now:
            request.status = "rejected"
            request.review_comment = "72 小时内未复核，已自动驳回"
            request.reviewed_at = now


@router.post(
    "/platform/tenants/{tenant_id}/lifecycle",
    response_model=TenantLifecycleResponse,
)
def run_tenant_lifecycle_action(
    tenant_id: UUID,
    payload: TenantLifecycleRequest,
    response: Response,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> TenantLifecycleResponse:
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id).with_for_update(key_share=True))
    if tenant is None:
        raise HTTPException(status_code=404, detail="未找到企业工作区")
    action = lifecycle_action(tenant.status, payload.action)
    if action is None:
        raise HTTPException(status_code=409, detail="当前租户状态不支持该操作")
    details = {
        "operation": payload.action,
        "from": tenant.status,
        "to": action.to_status,
        "reason": payload.reason,
    }
    if not review_required(action):
        record_lifecycle_audit(
            db, actor_id=user.id, tenant=tenant, action="tenant.status_changed", details=details
        )
        apply_transition(db, tenant, payload.action, action.to_status)
        db.commit()
        db.refresh(tenant)
        return TenantLifecycleResponse(tenant=_tenant_response(db, tenant))

    if not payload.reason:
        raise HTTPException(status_code=422, detail="停用与删除需填写原因")
    _expire_stale_operations(db)
    if db.scalar(
        select(PlatformOperationRequest.id).where(
            PlatformOperationRequest.target_tenant_id == tenant.id,
            PlatformOperationRequest.status == "pending",
        )
    ):
        raise HTTPException(status_code=409, detail="该租户已有待复核的操作")
    request = PlatformOperationRequest(
        operation=payload.action,
        target_tenant_id=tenant.id,
        from_status=tenant.status,
        to_status=action.to_status,
        reason=payload.reason,
        status="pending",
        requested_by=user.id,
        expires_at=datetime.now(UTC) + REVIEW_TIMEOUT,
    )
    db.add(request)
    db.flush()
    record_lifecycle_audit(
        db,
        actor_id=user.id,
        tenant=tenant,
        action="tenant.lifecycle_requested",
        details={**details, "operation_id": str(request.id)},
    )
    db.commit()
    db.refresh(tenant)
    response.status_code = status.HTTP_202_ACCEPTED
    return TenantLifecycleResponse(
        tenant=_tenant_response(db, tenant),
        operation=_operation_response(db, request),
    )


@router.get("/platform/operations", response_model=list[PlatformOperationResponse])
def list_platform_operations(
    status_filter: str | None = Query(
        default=None, alias="status", pattern="^(pending|succeeded|rejected)$"
    ),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> list[PlatformOperationResponse]:
    _expire_stale_operations(db)
    db.commit()
    statement = select(PlatformOperationRequest)
    if status_filter:
        statement = statement.where(PlatformOperationRequest.status == status_filter)
    requests = db.scalars(statement.order_by(PlatformOperationRequest.created_at.desc()).limit(200))
    return [_operation_response(db, request) for request in requests]


def _pending_operation_for_review(
    db: Session, operation_id: UUID, reviewer: User
) -> PlatformOperationRequest:
    _expire_stale_operations(db)
    request = db.scalar(
        select(PlatformOperationRequest)
        .where(PlatformOperationRequest.id == operation_id)
        .with_for_update()
    )
    if request is None:
        raise HTTPException(status_code=404, detail="未找到待复核操作")
    if request.status != "pending":
        db.commit()
        raise HTTPException(status_code=409, detail="该操作已处理或已超时")
    if request.requested_by == reviewer.id:
        raise HTTPException(status_code=403, detail="复核人不能是发起人")
    return request


@router.post(
    "/platform/operations/{operation_id}/approve",
    response_model=PlatformOperationResponse,
)
def approve_platform_operation(
    operation_id: UUID,
    payload: ReviewPlatformOperationRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformOperationResponse:
    request = _pending_operation_for_review(db, operation_id, user)
    tenant = db.scalar(
        select(Tenant).where(Tenant.id == request.target_tenant_id).with_for_update(key_share=True)
    )
    if tenant is None or tenant.status != request.from_status:
        raise HTTPException(status_code=409, detail="租户状态已变化，请驳回后重新发起")
    request.status = "succeeded"
    request.reviewed_by = user.id
    request.review_comment = payload.comment.strip() or None
    request.reviewed_at = datetime.now(UTC)
    record_lifecycle_audit(
        db,
        actor_id=user.id,
        tenant=tenant,
        action="tenant.status_changed",
        details={
            "operation": request.operation,
            "operation_id": str(request.id),
            "from": request.from_status,
            "to": request.to_status,
            "reason": request.reason,
            "requested_by": str(request.requested_by),
        },
    )
    apply_transition(db, tenant, request.operation, request.to_status)
    db.commit()
    return _operation_response(db, request)


@router.post(
    "/platform/operations/{operation_id}/reject",
    response_model=PlatformOperationResponse,
)
def reject_platform_operation(
    operation_id: UUID,
    payload: ReviewPlatformOperationRequest,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformOperationResponse:
    request = _pending_operation_for_review(db, operation_id, user)
    tenant = db.get(Tenant, request.target_tenant_id)
    request.status = "rejected"
    request.reviewed_by = user.id
    request.review_comment = payload.comment.strip() or None
    request.reviewed_at = datetime.now(UTC)
    if tenant is not None:
        record_lifecycle_audit(
            db,
            actor_id=user.id,
            tenant=tenant,
            action="tenant.lifecycle_rejected",
            details={"operation": request.operation, "operation_id": str(request.id)},
        )
    db.commit()
    return _operation_response(db, request)
