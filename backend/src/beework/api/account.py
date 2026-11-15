"""The signed-in person's own account (T-093, GLB-009): profile, password, two-step sign-in. Every endpoint is for *this* user only."""

from datetime import timedelta

import jwt
from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from beework import login_policy, login_security, totp
from beework.api.common import make_current_user_response, record_user_activity
from beework.auth import ACCESS_COOKIE, get_current_user, require_csrf
from beework.db import get_db
from beework.errors import ApiError
from beework.model_secrets import encrypt_model_api_key
from beework.models import AuthSession, User, utc_now
from beework.models.login_policy import MfaRecoveryCode, UserMfa
from beework.schemas import CurrentUserResponse
from beework.schemas.account import (
    MfaCode,
    MfaDisable,
    MfaSetup,
    PasswordChangeRequest,
    PasswordRules,
    ProfileWrite,
    RecoveryCodes,
    SecurityState,
)
from beework.security import decode_access_token, hash_password, verify_password

router = APIRouter()


def _restriction(request: Request) -> str | None:
    session = getattr(request.state, "auth_session", None)
    return session.restricted_reason if session is not None else None


def _unlock(db: Session, request: Request, user: User) -> None:
    """After the fix: recompute what still blocks this session; nothing left means it is a normal session."""
    session = getattr(request.state, "auth_session", None)
    if session is not None and session.restricted_reason:
        session.restricted_reason = login_policy.restriction_of(db, user)


@router.get("/auth/me/security", response_model=SecurityState)
def security_state(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SecurityState:
    effective = login_policy.effective_for(db, user)
    mfa = db.get(UserMfa, user.id)
    left = db.scalar(select(func.count()).select_from(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None))) or 0
    changed = user.password_changed_at or user.created_at
    expires = login_policy.aware(changed) + timedelta(days=effective.password_max_age_days) if effective.password_max_age_days else None
    return SecurityState(
        mfa_enabled=bool(mfa and mfa.enabled_at), mfa_pending_setup=bool(mfa and not mfa.enabled_at), mfa_required=effective.mfa_required, recovery_codes_left=left,
        password_changed_at=changed, password_expires_at=expires,
        password_rules=PasswordRules(min_length=effective.password_min_length, complexity=effective.password_complexity, max_age_days=effective.password_max_age_days),
        restriction=_restriction(request),  # type: ignore[arg-type]
    )


@router.patch("/auth/me/profile", response_model=CurrentUserResponse)
def update_profile(
    payload: ProfileWrite,
    request: Request,
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CurrentUserResponse:
    name = payload.display_name.strip()
    if not name:
        raise ApiError(422, "validation.invalid", "姓名不能为空")
    if name != user.display_name:
        user.display_name = name
        record_user_activity(db, user, "auth.profile_updated")
        db.commit()
    return make_current_user_response(db, user, _restriction(request))


@router.post("/auth/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    _: None = Depends(require_csrf),
    session_cookie: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """The old password is checked (wrong attempts count like failed sign-ins), the new one must satisfy the strictest policy of the person's
    tenants, and every other session of the account ends."""
    ip = request.client.host if request.client else None
    login_security.ensure_not_throttled(db, ip=ip, email=user.email)
    if not verify_password(payload.current_password, user.password_hash):
        locked = login_security.record_failure(db, ip=ip, email=user.email, user=user)
        db.commit()
        if locked is not None:
            raise locked
        raise ApiError(422, "auth.password_incorrect", "当前密码不正确")
    if verify_password(payload.new_password, user.password_hash):
        raise ApiError(422, "auth.password_unchanged", "新密码不能与当前密码相同")
    login_policy.check_password_for_user(db, user, payload.new_password)
    login_security.record_success(db, email=user.email)
    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = utc_now()
    try:
        _user_id, current_token = decode_access_token(session_cookie or "")
    except (jwt.InvalidTokenError, ValueError, KeyError):
        current_token = None
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.token_id != (current_token or "")).values(revoked_at=login_security.now()))
    record_user_activity(db, user, "auth.password_changed")
    db.flush()
    _unlock(db, request, user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -- two-step sign-in ---------------------------------------------------------------------------------------------


@router.post("/auth/me/mfa/setup", response_model=MfaSetup)
def mfa_setup(
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MfaSetup:
    """A new secret for the authenticator app. It does nothing until a code from the app confirms it."""
    existing = db.get(UserMfa, user.id)
    if existing is not None and existing.enabled_at is not None:
        raise ApiError(409, "auth.mfa_enabled", "已开启两步验证，如需更换请先关闭")
    secret = totp.new_secret()
    if existing is None:
        db.add(UserMfa(user_id=user.id, secret_encrypted=encrypt_model_api_key(secret)))
    else:
        existing.secret_encrypted, existing.last_used_step = encrypt_model_api_key(secret), None
    db.commit()
    return MfaSetup(secret=secret, uri=totp.provisioning_uri(secret, user.email))


def _new_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    codes = totp.new_recovery_codes()
    for code in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=totp.hash_recovery(code)))
    return codes


def _check_code(db: Session, user: User, mfa: UserMfa, code: str, request: Request) -> None:
    """A wrong code counts as a failed sign-in attempt, so a stolen session cannot be used to guess it."""
    ip = request.client.host if request.client else None
    login_security.ensure_not_throttled(db, ip=ip, email=user.email)
    step = totp.verify(login_policy.mfa_secret(mfa), code, mfa.last_used_step)
    if step is None:
        record_user_activity(db, user, "auth.mfa_failed", result="failure", details={"email": user.email})
        locked = login_security.record_failure(db, ip=ip, email=user.email, user=user)
        db.commit()
        if locked is not None:
            raise locked
        raise ApiError(422, "auth.mfa_invalid", "验证码不正确")
    mfa.last_used_step = step


@router.post("/auth/me/mfa/confirm", response_model=RecoveryCodes)
def mfa_confirm(
    payload: MfaCode,
    request: Request,
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryCodes:
    """The first code from the app turns two-step sign-in on and returns the recovery codes — the only time they are shown."""
    mfa = db.get(UserMfa, user.id)
    if mfa is None or mfa.enabled_at is not None:
        raise ApiError(409, "auth.mfa_not_pending", "请先生成密钥")
    _check_code(db, user, mfa, payload.code, request)
    mfa.enabled_at = utc_now()
    codes = _new_codes(db, user)
    record_user_activity(db, user, "auth.mfa_enabled")
    db.flush()
    _unlock(db, request, user)
    db.commit()
    return RecoveryCodes(recovery_codes=codes)


@router.post("/auth/me/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
def mfa_disable(
    payload: MfaDisable,
    request: Request,
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    mfa = db.get(UserMfa, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise ApiError(409, "auth.mfa_not_enabled", "尚未开启两步验证")
    if login_policy.effective_for(db, user).mfa_required:
        raise ApiError(409, "auth.mfa_required", "企业要求开启两步验证，不能关闭")
    if not verify_password(payload.password, user.password_hash):
        raise ApiError(422, "auth.password_incorrect", "当前密码不正确")
    _check_code(db, user, mfa, payload.code, request)
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    db.delete(mfa)
    record_user_activity(db, user, "auth.mfa_disabled")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/me/mfa/recovery-codes", response_model=RecoveryCodes)
def mfa_new_recovery_codes(
    payload: MfaCode,
    request: Request,
    _: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryCodes:
    """A fresh set of recovery codes (the old ones stop working); needs a current code."""
    mfa = db.get(UserMfa, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise ApiError(409, "auth.mfa_not_enabled", "尚未开启两步验证")
    _check_code(db, user, mfa, payload.code, request)
    codes = _new_codes(db, user)
    record_user_activity(db, user, "auth.mfa_recovery_codes_renewed")
    db.commit()
    return RecoveryCodes(recovery_codes=codes)
