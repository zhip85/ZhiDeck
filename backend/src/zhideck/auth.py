import secrets
from datetime import UTC, timedelta
from uuid import UUID

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import logging_setup, login_policy, login_security
from zhideck.config import settings
from zhideck.custom_domain_service import custom_domain_tenant_for_request, origin_is_allowed
from zhideck.db import get_db
from zhideck.errors import ApiError
from zhideck.models import AuthSession, Membership, Tenant, User
from zhideck.rbac import PORTAL_ONLY_ROLES
from zhideck.security import decode_access_token
from zhideck.tenant_access import READ_METHODS, tenant_access_mode

# A session that has to enrol in two-step sign-in or replace an expired password may only call the account endpoints until it has.
RESTRICTED_ALLOWED_PREFIX = "/api/v1/auth/"
RESTRICTION_MESSAGES = {"mfa_enroll": "企业要求开启两步验证，请先在个人资料里完成绑定", "password_expired": "密码已过期，请先修改密码"}
ACCESS_COOKIE = "zhideck_session"
CSRF_COOKIE = "zhideck_csrf"
LEGACY_ACCESS_COOKIE = "beework_session"
LEGACY_CSRF_COOKIE = "beework_csrf"


def get_session_cookie(
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
) -> str | None:
    if ACCESS_COOKIE in request.cookies:
        return session_cookie
    return request.cookies.get(LEGACY_ACCESS_COOKIE)


def set_session_cookies(response: Response, session_token: str, csrf_token: str, *, max_age: int) -> None:
    options = {"max_age": max_age, "secure": settings.auth_cookie_secure, "samesite": "strict", "path": "/"}
    response.set_cookie(ACCESS_COOKIE, session_token, httponly=True, **options)
    response.set_cookie(CSRF_COOKIE, csrf_token, **options)
    clear_session_cookies(response, legacy_only=True)


def clear_session_cookies(response: Response, *, legacy_only: bool = False) -> None:
    names = [LEGACY_ACCESS_COOKIE, LEGACY_CSRF_COOKIE]
    if not legacy_only:
        names += [ACCESS_COOKIE, CSRF_COOKIE]
    for name in names:
        response.delete_cookie(
            name, path="/", samesite="strict", secure=settings.auth_cookie_secure,
            httponly=name in (ACCESS_COOKIE, LEGACY_ACCESS_COOKIE),
        )


def migrate_session_cookies(request: Request, response: Response) -> None:
    credentials = getattr(request.state, "legacy_session_cookies", None)
    if credentials is None or response.status_code >= 400:
        return
    if any(cookie.startswith(f"{ACCESS_COOKIE}=") for cookie in response.headers.getlist("set-cookie")):
        return  # The route already changed the session.
    session_token, csrf_token, expires_at = credentials
    max_age = int((expires_at - login_security.now()).total_seconds())
    if max_age > 0:
        set_session_cookies(response, session_token, csrf_token, max_age=max_age)
        response.headers["Cache-Control"] = "no-store"


def get_current_user(
    request: Request,
    session_cookie: str | None = Depends(get_session_cookie),
    db: Session = Depends(get_db),
) -> User:
    if not session_cookie:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    try:
        user_id, token_id = decode_access_token(session_cookie)
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
        ) from None

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不可用")
    current = login_security.now()
    auth_session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_id == token_id,
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > current,
        )
    )
    if auth_session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效，请重新登录",
        )
    last_active = auth_session.last_active_at or auth_session.created_at
    last_active = last_active if last_active.tzinfo else last_active.replace(tzinfo=UTC)
    idle = current - last_active
    if idle > timedelta(minutes=login_policy.effective_for(db, user).session_idle_minutes):  # the shortest timeout of the user's tenants (T-093)
        auth_session.revoked_at = current
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已因长时间无操作而失效，请重新登录",
        )
    # Every request slides the idle window, except background polling (the bell, badges), which would otherwise
    # keep an abandoned tab signed in for ever.
    if request.headers.get("X-Background-Request") != "1" and idle >= login_security.SESSION_ACTIVITY_WRITE_INTERVAL:
        auth_session.last_active_at = current
        db.commit()
    request.state.auth_session = auth_session
    if auth_session.restricted_reason and not request.url.path.startswith(RESTRICTED_ALLOWED_PREFIX):
        raise ApiError(403, "auth.restricted", RESTRICTION_MESSAGES.get(auth_session.restricted_reason, "请先完成账号安全设置"))
    if ACCESS_COOKIE not in request.cookies and (csrf := request.cookies.get(LEGACY_CSRF_COOKIE)):
        request.state.legacy_session_cookies = (session_cookie, csrf, login_policy.aware(auth_session.expires_at))
    return user


def require_csrf(
    request: Request,
    csrf_cookie: str | None = Cookie(default=None, alias=CSRF_COOKIE),
    csrf_header: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: Session = Depends(get_db),
) -> None:
    # Select the matching pair before comparing the token. A new session must never accept a stale legacy token.
    legacy_session = ACCESS_COOKIE not in request.cookies and LEGACY_ACCESS_COOKIE in request.cookies
    if legacy_session:
        csrf_cookie = request.cookies.get(LEGACY_CSRF_COOKIE)
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(
        csrf_cookie, csrf_header
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="安全校验失败，请刷新页面后重试",
        )
    origin = request.headers.get("origin")
    if not origin_is_allowed(db, origin):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="请求来源不合法")


def _resolve_tenant_membership(
    request: Request, user: User, tenant_id_header: str | None, db: Session, *, writable_when_read_only: bool,
    hide_foreign_tenant: bool = False,
) -> Membership:
    query = select(Membership).where(
        Membership.user_id == user.id,
        Membership.status == "active",
    )
    tenant_id: UUID | None = None
    if tenant_id_header:
        try:
            tenant_id = UUID(tenant_id_header)
        except ValueError:
            raise HTTPException(status_code=400, detail="租户 ID 格式无效") from None
    # A white-label host belongs to one tenant (T-124 CR-03): it picks the workspace, and a client cannot steer a request
    # that arrived on it to another tenant with X-Tenant-ID.
    host_tenant_id = custom_domain_tenant_for_request(db, request)
    if host_tenant_id is not None:
        if tenant_id is not None and tenant_id != host_tenant_id:
            if hide_foreign_tenant:
                raise HTTPException(status_code=404, detail="未找到企业工作区")
            raise HTTPException(status_code=403, detail="此域名只能访问其所属的企业工作区")
        tenant_id = host_tenant_id
    if tenant_id is not None:
        query = query.where(Membership.tenant_id == tenant_id)
    memberships = list(db.scalars(query))
    if not memberships:
        if hide_foreign_tenant and tenant_id is not None and db.scalar(
            select(Membership.id).where(Membership.user_id == user.id, Membership.status == "active").limit(1)
        ) is not None:
            raise HTTPException(status_code=404, detail="未找到企业工作区")
        raise HTTPException(status_code=403, detail="你没有此企业的访问权限")
    if len(memberships) > 1:
        raise HTTPException(status_code=400, detail="请先选择一个企业工作区")
    membership = memberships[0]
    request.state.tenant_id = membership.tenant_id  # read by the request-metrics middleware
    logging_setup.bind(tenant_id=membership.tenant_id)
    policy = login_policy.get_policy(db, membership.tenant_id)
    ip = request.client.host if request.client else None
    if not login_policy.ip_allowed(policy.ip_allowlist, ip):
        login_policy.refuse_ip(db, membership.tenant_id, ip)  # 403 auth.ip_denied (T-093)
    tenant = db.get(Tenant, membership.tenant_id)
    access_mode = tenant_access_mode(tenant.status, membership.role) if tenant else None
    if access_mode is None:
        raise HTTPException(status_code=403, detail="此企业工作区已停用")
    if access_mode == "read_only" and request.method not in READ_METHODS and not writable_when_read_only:
        raise HTTPException(status_code=403, detail="企业工作区当前为只读状态，仅可查看与导出")
    return membership


def get_tenant_membership(
    request: Request,
    user: User = Depends(get_current_user),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: Session = Depends(get_db),
) -> Membership:
    return _resolve_tenant_membership(request, user, tenant_id_header, db, writable_when_read_only=False)


def get_isolated_tenant_membership(
    request: Request,
    user: User = Depends(get_current_user),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: Session = Depends(get_db),
) -> Membership:
    return _resolve_tenant_membership(
        request, user, tenant_id_header, db, writable_when_read_only=False, hide_foreign_tenant=True,
    )


def get_console_membership(membership: Membership = Depends(get_tenant_membership)) -> Membership:
    """A tenant membership that may use the management console — portal-only ``employee`` members may not."""
    if membership.role in PORTAL_ONLY_ROLES:
        raise HTTPException(status_code=403, detail="当前角色无权访问管理控制台")
    return membership


def get_tenant_membership_for_own_state(
    request: Request,
    user: User = Depends(get_current_user),
    tenant_id_header: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: Session = Depends(get_db),
) -> Membership:
    """Like ``get_tenant_membership`` but still writable in a read-only workspace.

    Only for endpoints that change the caller's own per-user state (e.g. marking notifications read); the
    status-change notice itself is delivered exactly when a workspace turns read-only or suspended.
    """
    return _resolve_tenant_membership(request, user, tenant_id_header, db, writable_when_read_only=True)


def require_tenant_roles(*roles: str, hide_foreign_tenant: bool = False):
    resolve_membership = get_isolated_tenant_membership if hide_foreign_tenant else get_tenant_membership

    def dependency(
        membership: Membership = Depends(resolve_membership),
    ) -> Membership:
        if membership.role not in roles:
            raise HTTPException(status_code=403, detail="当前角色无权执行此操作")
        return membership

    return dependency
