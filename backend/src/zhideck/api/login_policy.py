"""The tenant's sign-in policy (T-093, SET-032)."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import login_policy as service
from zhideck import login_security
from zhideck.api.conventions import ApiError, check_row_version
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.entitlements import ensure_entitlement
from zhideck.models import AuditEvent, Membership, utc_now
from zhideck.models.login_policy import TenantLoginPolicy
from zhideck.rbac import require_tenant_permission
from zhideck.schemas.account import LoginPolicyResponse, LoginPolicyWrite

router = APIRouter()


def _response(row: TenantLoginPolicy | None, ip: str | None) -> LoginPolicyResponse:
    policy = service.policy_of(row)
    return LoginPolicyResponse(
        enforce_sso=policy.enforce_sso, mfa_mode=policy.mfa_mode, password_min_length=policy.password_min_length, password_complexity=policy.password_complexity,
        password_max_age_days=policy.password_max_age_days, session_idle_minutes=policy.session_idle_minutes, ip_allowlist=list(policy.ip_allowlist),
        row_version=row.row_version if row else 0, your_ip=ip, lockout_max_failures=login_security.ACCOUNT_MAX_FAILURES,
        lockout_minutes=int(login_security.ACCOUNT_LOCK.total_seconds() // 60), sso_available=False, updated_at=row.updated_at if row else None,
    )


def _row(db: Session, membership: Membership) -> TenantLoginPolicy | None:
    return db.scalar(select(TenantLoginPolicy).where(TenantLoginPolicy.tenant_id == membership.tenant_id))


@router.get("/tenant/login-policy", response_model=LoginPolicyResponse)
def read_policy(request: Request, membership: Membership = Depends(require_tenant_permission("settings:view")), db: Session = Depends(get_db)) -> LoginPolicyResponse:
    return _response(_row(db, membership), request.client.host if request.client else None)


@router.put("/tenant/login-policy", response_model=LoginPolicyResponse)
def save_policy(
    payload: LoginPolicyWrite,
    request: Request,
    membership: Membership = Depends(require_tenant_permission("settings:edit")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> LoginPolicyResponse:
    ip = request.client.host if request.client else None
    row = _row(db, membership)
    if row is not None and payload.row_version is not None:
        check_row_version(row, payload.row_version, db)
    if payload.enforce_sso:
        ensure_entitlement(db, membership.tenant_id, "sso")  # T-170: the plan is checked first, so a standard tenant is told to upgrade
        # Turning it on with no identity provider would lock every member out; SSO arrives with T-091.
        raise ApiError(409, "login_policy.sso_unavailable", "尚未配置单点登录（SSO）身份提供方，不能开启强制 SSO")
    allowlist = service.normalize_cidrs(payload.ip_allowlist)
    if allowlist and not service.ip_allowed(allowlist, ip):
        raise ApiError(422, "login_policy.locks_you_out", f"当前操作所在的 IP（{ip}）不在白名单内，保存后你会被锁在外面")
    before = service.policy_of(row)
    if row is None:
        row = TenantLoginPolicy(tenant_id=membership.tenant_id)
        db.add(row)
    row.enforce_sso, row.mfa_mode = False, payload.mfa_mode
    row.password_min_length, row.password_complexity, row.password_max_age_days = payload.password_min_length, payload.password_complexity, payload.password_max_age_days
    row.session_idle_minutes, row.ip_allowlist = payload.session_idle_minutes, allowlist
    row.updated_by, row.updated_at = membership.user_id, utc_now()
    row.row_version = (row.row_version or 0) + 1 if row.row_version else 1
    after = service.policy_of(row)
    changed = sorted(name for name in ("mfa_mode", "password_min_length", "password_complexity", "password_max_age_days", "session_idle_minutes", "ip_allowlist") if getattr(before, name) != getattr(after, name))
    db.add(AuditEvent(tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action="login_policy.updated", details={"fields": ",".join(changed)}))
    db.commit()
    return _response(row, ip)
