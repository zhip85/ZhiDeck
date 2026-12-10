"""Choosing a new password through an emailed one-time link.

The administrator never sees or sets anyone's password: "send a reset email" only mails the account's own address. A request for an unknown
or inactive address behaves exactly like a real one from the outside, so the form cannot be used to find out who has an account.
"""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from zhideck import login_policy, login_security
from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.mail import MailRateLimited, normalize_locale, send_mail
from zhideck.models import AuthSession, Membership, User
from zhideck.models.login_policy import PasswordResetToken
from zhideck.security import hash_password, verify_password

LIFETIME = timedelta(hours=1)
MIN_INTERVAL = timedelta(seconds=60)  # one link per account per minute: a form is not a mail cannon


def _invalid() -> ApiError:
    return ApiError(422, "auth.reset_link_invalid", "重置链接无效或已过期，请重新申请")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def send_reset(db: Session, user: User, *, requested_by: str = "self") -> bool:
    """Mail a fresh reset link to the account. False when nothing was sent (too soon after the last one, or the mail was rate limited)."""
    now = datetime.now(UTC)
    latest = db.scalar(select(PasswordResetToken.created_at).where(PasswordResetToken.user_id == user.id).order_by(PasswordResetToken.created_at.desc()).limit(1))
    if latest is not None and (latest if latest.tzinfo else latest.replace(tzinfo=UTC)) > now - MIN_INTERVAL:
        return False
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)))
    token = secrets.token_urlsafe(32)
    row = PasswordResetToken(user_id=user.id, token_hash=_hash(token), expires_at=now + LIFETIME, requested_by=requested_by)
    db.add(row)
    db.flush()
    tenant_id = db.scalar(select(Membership.tenant_id).where(Membership.user_id == user.id, Membership.status == "active").limit(1))
    try:
        send_mail(
            db, tenant_id=tenant_id, to=user.email, template="password_reset", locale=normalize_locale(getattr(user, "locale", None)),
            context={"user_name": user.display_name, "reset_url": f"{settings.app_origin}/reset-password?token={token}",
                     "expires_at": row.expires_at.strftime("%Y-%m-%d %H:%M UTC")},
        )
    except MailRateLimited:
        db.rollback()
        return False
    return True


def request_reset(db: Session, email: str) -> None:
    """The public "forgot password" form: sends a link if the address belongs to an active account, says nothing either way."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is not None and user.is_active:
        send_reset(db, user)
    db.commit()


def reset_password(db: Session, token: str, new_password: str) -> User:
    now = datetime.now(UTC)
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == _hash(token)))
    expires = row.expires_at if row is not None else None
    if row is None or row.used_at is not None or expires is None or (expires if expires.tzinfo else expires.replace(tzinfo=UTC)) <= now:
        raise _invalid()
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise _invalid()
    if verify_password(new_password, user.password_hash):
        raise ApiError(422, "auth.password_unchanged", "新密码不能与当前密码相同")
    login_policy.check_password_for_user(db, user, new_password)
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now
    row.used_at = now
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).values(revoked_at=now))
    login_security.record_success(db, email=user.email)  # a locked-out person who has just proved they own the mailbox is not locked out any more
    return user
