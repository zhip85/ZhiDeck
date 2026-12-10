"""T-100: commit each initialization step with its checkpoint and audit atomically."""
import hashlib
import secrets
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from zhideck.api.common import lock_tenant
from zhideck.approvals import ensure_policies
from zhideck.component_service import provision_tenant_components
from zhideck.config import settings
from zhideck.entitlements import create_subscription
from zhideck.errors import ApiError
from zhideck.governance.tenant_glossary import preset_for_tenant
from zhideck.mail import MailRateLimited, send_mail
from zhideck.models import (
    AUDIT_ACTION_DESCRIPTIONS,
    MemberInvitation,
    Membership,
    Organization,
    Tenant,
    User,
)
from zhideck.models.tenant_provisioning import TenantProvisioning
from zhideck.tenant_lifecycle import record_lifecycle_audit
from zhideck.tenant_profiles import profile_of
from zhideck.worker.queue import job_handler

STEPS = ("record", "organization", "roles", "security", "templates", "subscription", "administrator")
AUDIT_ACTION_DESCRIPTIONS.update({
    "tenant.provision_step": "执行租户开通步骤",
    "tenant.provision_requested": "提交租户开通",
    "tenant.provision_retry": "重试租户开通",
    "tenant.provision_failed": "租户开通步骤失败",
})

FAILURES = {
    "admin_email_conflict": "管理员邮箱已被其他账号注册，请联系平台核对管理员账号后处理开通申请。",
    "root_missing": "缺少根组织，请联系平台检查组织初始化数据后重试。",
    "mail_rate_limited": "邀请邮件达到发送频率限制，请等待一分钟后重试。",
    "database_conflict": "初始化数据发生唯一性或关联冲突，请联系平台核对已有数据后重试。",
    "database_unavailable": "数据库暂不可用，请检查数据库连接与服务状态后重试。",
    "invalid_configuration": "初始化配置校验失败，请联系平台检查套餐、权益或组件配置后重试。",
    "internal_error": "初始化发生内部错误，请向平台提供开通任务 ID 与失败步骤以检查对应处理器。",
}


class ProvisioningStepError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def safe_failure(exc: Exception) -> str:
    """Persist only allowlisted categories and remediation; never copy exception text or SQL parameters."""
    if isinstance(exc, ProvisioningStepError):
        code = exc.code if exc.code in FAILURES else "internal_error"
    elif isinstance(exc, MailRateLimited):
        code = "mail_rate_limited"
    elif isinstance(exc, IntegrityError):
        code = "database_conflict"
    elif isinstance(exc, OperationalError):
        code = "database_unavailable"
    elif isinstance(exc, ApiError) and exc.status_code in (400, 404, 409, 422):
        code = "invalid_configuration"
    else:
        code = "internal_error"
    return f"[{code}] {FAILURES[code]}"


def apply_step(db: Session, row: TenantProvisioning, tenant: Tenant, step: str) -> None:
    config = row.config
    if step == "organization":
        db.add(Organization(tenant_id=tenant.id, name=tenant.name))
    elif step == "roles":
        # Built-in roles are centrally defined in RBAC, not tenant copies. Approval policies are tenant-specific.
        ensure_policies(db, tenant.id)
    elif step == "security":
        # Platform security rules are inherited at read time; industry glossary inheritance is a persisted selection.
        preset_for_tenant(db, tenant)
    elif step == "templates":
        provision_tenant_components(db, tenant.id)
    elif step == "subscription":
        subscription = create_subscription(db, tenant, seats=tenant.seat_limit,
                            portal_mode=config.get("portal_mode"), portal_seats=config.get("portal_seats"),
                            portal_overage=config.get("portal_overage"), provisioning=True)
        profile = profile_of(db, tenant)
        if profile.contract_end:
            subscription.renews_at = datetime.combine(profile.contract_end, time.max, UTC)
        from zhideck.tenant_addons import apply_addons

        apply_addons(db, subscription, config.get("addons", []))
    elif step == "administrator":
        from zhideck.tenant_contact_setup import initialize_billing_contact
        profile = profile_of(db, tenant)
        db.add(profile)
        if db.scalar(select(User.id).where(User.email == config["admin_email"])):
            raise ProvisioningStepError("admin_email_conflict")
        root = db.scalar(select(Organization).where(Organization.tenant_id == tenant.id, Organization.parent_id.is_(None)))
        if root is None:
            raise ProvisioningStepError("root_missing")
        if config["send_admin_invitation"]:
            token = secrets.token_urlsafe(32)
            expires = datetime.now(UTC) + timedelta(days=7)
            invitation = MemberInvitation(
                tenant_id=tenant.id, email=config["admin_email"], invitee_name=config["admin_name"],
                role="tenant_admin", organization_id=root.id, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                status="pending", invited_by=row.requested_by, expires_at=expires,
            )
            db.add(invitation)
            db.flush()
            profile.primary_invitation_id = invitation.id
            send_mail(db, tenant_id=tenant.id, to=config["admin_email"], template="tenant_admin_invitation",
                      context={"tenant_name": tenant.name, "admin_name": config["admin_name"],
                               "invitation_url": f"{settings.app_origin}/invite?token={token}",
                               "expires_at": expires.strftime("%Y-%m-%d %H:%M UTC")}, locale=config["locale"])
        else:
            admin = User(email=config["admin_email"], display_name=config["admin_name"],
                         password_hash=config["password_hash"], is_platform_admin=False)
            db.add(admin)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=admin.id, organization_id=root.id, role="tenant_admin"))
            profile.primary_user_id = admin.id
        initialize_billing_contact(db, tenant, profile, config, row.requested_by)
        if config.get("requested_isolation", "shared") != "shared":
            record_lifecycle_audit(db, actor_id=row.requested_by, tenant=tenant, action="tenant.migration_requested",
                details={"reason": "需制定迁移计划与停机窗口", "status": "pending", "requested_isolation": config["requested_isolation"], "actual_isolation": "shared"})
        tenant.status = config["final_status"]
        tenant.status_changed_at = datetime.now(UTC)
        if tenant.status == "trial":
            start = datetime.combine(date.fromisoformat(config["trial_start"]), time.min, UTC) if config.get("trial_start") else datetime.now(UTC)
            tenant.trial_ends_at = start + timedelta(days=config["trial_days"])
            from zhideck.models.plans import TenantSubscription

            subscription = db.scalar(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant.id, TenantSubscription.is_current.is_(True)))
            subscription.renews_at = tenant.trial_ends_at
        # Password hashes are no longer needed in the initialization request after the account has been created.
        row.config = {k: v for k, v in config.items() if k != "password_hash"}


@job_handler("tenant.provision")
def provision_tenant(db: Session, payload: dict) -> None:
    provision_id = UUID(payload["provision_id"])
    for step in STEPS:
        try:
            row = db.scalar(select(TenantProvisioning).where(TenantProvisioning.id == provision_id)
                            .with_for_update().execution_options(populate_existing=True))
            if row is None or row.status == "succeeded":
                return
            if step in row.completed:
                continue
            tenant = lock_tenant(db, row.tenant_id)
            if tenant.status != "provisioning":
                raise ValueError("tenant no longer available for provisioning")
            apply_step(db, row, tenant, step)
            row.completed = [*row.completed, step]
            row.status = "succeeded" if step == STEPS[-1] else "running"
            row.failed_step, row.error = None, None
            record_lifecycle_audit(db, actor_id=row.requested_by, tenant=tenant,
                                   action="tenant.provision_step", details={"step": step, "reason": "租户开通"})
            db.commit()
        except Exception as exc:
            failure = safe_failure(exc)
            db.rollback()
            row = db.scalar(select(TenantProvisioning).where(TenantProvisioning.id == provision_id).with_for_update())
            if row is not None and row.status != "succeeded":
                row.status, row.failed_step, row.error = "failed", step, failure
                tenant = db.get(Tenant, row.tenant_id)
                record_lifecycle_audit(db, actor_id=row.requested_by, tenant=tenant,
                                       action="tenant.provision_failed", details={"step": step, "error": failure, "provision_id": str(row.id)})
                db.commit()
            # Public job errors must not include an email, password hash, token or provider response.
            raise RuntimeError(f"tenant provisioning failed at {step}: {failure}") from None
