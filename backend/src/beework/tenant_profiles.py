"""Tenant identity and ownership rules, shared by platform and member operations."""
from uuid import UUID

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from beework.errors import ApiError
from beework.models import AUDIT_ACTION_DESCRIPTIONS, MemberInvitation, Membership, Tenant, User
from beework.models.tenant_profile import TenantProfile

AUDIT_ACTION_DESCRIPTIONS.update({
    "tenant.profile_updated": "更新租户企业资料",
    "tenant.primary_transferred": "转交租户主管理员",
    "tenant.primary_invited": "邀请新的租户主管理员",
    "tenant.contact_created": "新增租户联系人",
    "tenant.contact_resent": "重发租户联系人邀请",
    "tenant.contact_removed": "移除租户联系人身份",
    "tenant.migration_requested": "申请租户区域或隔离迁移",
})


def ensure_identity_editable(tenant: Tenant) -> None:
    if tenant.status in ("provisioning", "deleted", "pending_deletion"):
        raise ApiError(409, "tenant.not_editable", "当前租户状态不允许修改资料或管理员")


def profile_of(db: Session, tenant: Tenant) -> TenantProfile:
    """Return persisted metadata or a read-only legacy view; GET does not initialize database rows."""
    profile = db.get(TenantProfile, tenant.id)
    if profile is not None:
        return profile
    primary = db.scalar(select(Membership.user_id).join(User, User.id == Membership.user_id).where(
        Membership.tenant_id == tenant.id, Membership.role == "tenant_admin",
    ).order_by(case(((Membership.status == "active") & User.is_active.is_(True), 0), else_=1), Membership.created_at, Membership.id).limit(1))
    invitation = None if primary else db.scalar(select(MemberInvitation.id).where(
        MemberInvitation.tenant_id == tenant.id, MemberInvitation.role == "tenant_admin", MemberInvitation.status.in_(("pending", "expired")),
    ).order_by(MemberInvitation.created_at, MemberInvitation.id).limit(1))
    return TenantProfile(tenant_id=tenant.id, code=tenant.slug.upper(), opening="legacy", company_size="", country="", admin_phone="",
                         primary_user_id=primary, primary_invitation_id=invitation, row_version=1)


def initialize_profile(db: Session, tenant: Tenant, values: dict) -> TenantProfile:
    profile = TenantProfile(tenant_id=tenant.id, code=values.get("code") or tenant.slug.upper(), opening=values.get("provisioning", "legacy"),
                            company_size=values.get("company_size", ""), country=values.get("country", ""), admin_phone=values.get("admin_phone", ""),
                            customer_success_id=values.get("customer_success_id"), contract_start=values.get("contract_start"), contract_end=values.get("contract_end"))
    owner_id = profile.customer_success_id
    if owner_id:
        owner = db.get(User, owner_id)
        if owner is None or not owner.is_active or not owner.is_platform_admin:
            raise ApiError(422, "tenant.invalid_owner", "客户成功负责人必须是启用的平台管理员")
    db.add(profile)
    db.flush()
    return profile


def protect_primary(db: Session, tenant_id: UUID, user_id: UUID) -> None:
    profile = db.get(TenantProfile, tenant_id)
    if profile is not None and profile.primary_user_id == user_id:
        raise ApiError(409, "tenant.primary_protected", "主管理员不能移除、停用或降级，请先转交主管理员身份")
