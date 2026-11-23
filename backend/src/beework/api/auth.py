from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import login_policy, login_security, password_reset, totp
from beework.api.common import (
    create_login_session,
    make_current_user_response,
    record_user_activity,
)
from beework.auth import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    get_current_user,
    require_csrf,
)
from beework.db import get_db
from beework.errors import ApiError
from beework.events import emit_event
from beework.models import (
    AuthSession,
    Membership,
    User,
)
from beework.models.login_policy import MfaRecoveryCode, UserMfa
from beework.schemas import (
    CurrentUserResponse,
    LoginRequest,
    MfaChallenge,
    MfaLoginRequest,
    TenantMembershipResponse,
    UserPreferencesRequest,
)
from beework.schemas.account import ForgotPasswordRequest, ResetPasswordRequest
from beework.security import (
    DUMMY_PASSWORD_HASH,
    decode_access_token,
    verify_password,
)

router = APIRouter()


def _finish_login(db: Session, user: User, response: Response) -> CurrentUserResponse:
    """Everything that is done once the person is who they say they are: the session (restricted when something must be fixed first), the audit entry."""
    current = make_current_user_response(db, user)
    if not user.is_platform_admin and not current.memberships:
        raise HTTPException(status_code=403, detail="账号当前没有可用的企业工作区")
    restriction = login_policy.restriction_of(db, user)
    create_login_session(db, user, response, restriction)
    record_user_activity(db, user, "auth.login")
    db.commit()
    return make_current_user_response(db, user, restriction)


def _sso_required(db: Session, user: User) -> bool:
    """Forced SSO: a member of a tenant that turned it on may only sign in through the identity provider; tenant administrators keep the password
    as an emergency way in (SET-032)."""
    for membership in db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.status == "active")):
        if login_policy.get_policy(db, membership.tenant_id).enforce_sso and membership.role != "tenant_admin":
            return True
    return False


@router.post("/auth/login", response_model=CurrentUserResponse | MfaChallenge)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> CurrentUserResponse | MfaChallenge:
    email = str(payload.email).strip().lower()
    ip = request.client.host if request.client else None
    login_security.ensure_not_throttled(db, ip=ip, email=email)
    user = db.scalar(select(User).where(User.email == email))
    # A password check runs for unknown accounts too, so timing does not reveal which emails exist.
    password_ok = verify_password(payload.password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not user or not user.is_active or not password_ok:
        if user and user.is_active:
            record_user_activity(
                db,
                user,
                "auth.login_failed",
                result="failure",
                details={"email": email},
            )
        locked = login_security.record_failure(db, ip=ip, email=email, user=user if user and user.is_active else None)
        db.commit()
        if locked is not None:
            raise locked
        raise HTTPException(status_code=401, detail="邮箱或密码不正确")
    if _sso_required(db, user):
        raise ApiError(403, "auth.sso_required", "企业要求通过单点登录（SSO）登录")
    if login_policy.has_mfa(db, user):
        # The password was right, but the failures only reset once the second step is too (otherwise a stolen password could clear the counter).
        return MfaChallenge(mfa_token=login_policy.issue_mfa_token(user.id))
    login_security.record_success(db, email=email)
    return _finish_login(db, user, response)


def _mfa_failed(db: Session, user: User, ip: str | None) -> None:
    record_user_activity(db, user, "auth.mfa_failed", result="failure", details={"email": user.email})
    for tenant_id in db.scalars(select(Membership.tenant_id).where(Membership.user_id == user.id, Membership.status == "active")):
        emit_event(db, tenant_id, "security.event", {"kind": "mfa_failed", "user_id": str(user.id)})  # who hears of it is the tenant's choice
    locked = login_security.record_failure(db, ip=ip, email=user.email, user=user)  # guessing codes counts like guessing passwords
    db.commit()
    if locked is not None:
        raise locked
    raise ApiError(401, "auth.mfa_invalid", "验证码不正确")


@router.post("/auth/login/mfa", response_model=CurrentUserResponse)
def login_mfa(
    payload: MfaLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    """The second step: the code of the authenticator app, or one recovery code (single use)."""
    user = db.get(User, login_policy.read_mfa_token(payload.mfa_token))
    if user is None or not user.is_active:
        raise ApiError(401, "auth.mfa_token_invalid", "验证已过期，请重新输入密码")
    ip = request.client.host if request.client else None
    login_security.ensure_not_throttled(db, ip=ip, email=user.email)
    mfa = db.get(UserMfa, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise ApiError(401, "auth.mfa_token_invalid", "验证已过期，请重新输入密码")
    if payload.code:
        step = totp.verify(login_policy.mfa_secret(mfa), payload.code, mfa.last_used_step)
        if step is None:
            _mfa_failed(db, user, ip)
        mfa.last_used_step = step  # the same code cannot be used again, however quickly it is replayed
    elif payload.recovery_code:
        code = db.scalar(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.code_hash == totp.hash_recovery(payload.recovery_code), MfaRecoveryCode.used_at.is_(None)))
        if code is None:
            _mfa_failed(db, user, ip)
        code.used_at = login_security.now()
        record_user_activity(db, user, "auth.mfa_recovery_used")
    else:
        raise ApiError(422, "auth.mfa_code_missing", "请输入验证码或恢复码")
    login_security.record_success(db, email=user.email)
    return _finish_login(db, user, response)


@router.post("/auth/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    """The "forgot password" form. The answer is the same whether or not the address has an account, so it reveals nothing about who does."""
    password_reset.request_reset(db, payload.email)
    return {"status": "accepted"}


@router.post("/auth/password/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)) -> Response:
    """Set a new password with the one-time link from the email. Every session of the account ends, and a lock-out is lifted."""
    user = password_reset.reset_password(db, payload.token, payload.new_password)
    record_user_activity(db, user, "auth.password_reset")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    _: None = Depends(require_csrf),
    session_cookie: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
    db: Session = Depends(get_db),
) -> Response:
    if session_cookie:
        try:
            _, token_id = decode_access_token(session_cookie)
        except (jwt.InvalidTokenError, ValueError, KeyError):
            token_id = ""
        if token_id:
            auth_session = db.scalar(
                select(AuthSession).where(AuthSession.token_id == token_id)
            )
            if auth_session and auth_session.revoked_at is None:
                auth_session.revoked_at = datetime.now(UTC)
                user = db.get(User, auth_session.user_id)
                if user:
                    record_user_activity(db, user, "auth.logout")
                db.commit()
    response.delete_cookie(ACCESS_COOKIE, path="/", samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="strict")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/auth/me", response_model=CurrentUserResponse)
def current_user(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    session = getattr(request.state, "auth_session", None)
    return make_current_user_response(db, user, session.restricted_reason if session is not None else None)


@router.patch("/auth/me/preferences", response_model=CurrentUserResponse)
def update_preferences(
    payload: UserPreferencesRequest,
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    changes: dict[str, str] = {}
    if payload.locale is not None and user.locale != payload.locale:
        user.locale = payload.locale
        changes["locale"] = payload.locale
    if payload.sidebar_collapsed is not None and user.sidebar_collapsed != payload.sidebar_collapsed:
        user.sidebar_collapsed = payload.sidebar_collapsed
        changes["sidebar_collapsed"] = str(payload.sidebar_collapsed).lower()
    if changes:
        record_user_activity(db, user, "auth.preferences_updated", details=changes)
        db.commit()
    return make_current_user_response(db, user)


@router.get("/tenants", response_model=list[TenantMembershipResponse])
def list_tenants(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TenantMembershipResponse]:
    return make_current_user_response(db, user).memberships
