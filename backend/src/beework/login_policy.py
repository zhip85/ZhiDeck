"""Sign-in policy (T-093, SET-032): what a tenant requires, and what that means for one user.

A user can belong to several tenants, so the policy that applies to a person is the *strictest* of their active memberships' tenants:
two-step sign-in if any of them asks for it, the longest minimum password length and any complexity rule, the shortest password lifetime
and the shortest idle timeout. The IP allow-list is different: it belongs to a tenant and is checked on every request into that tenant.
"""

import ipaddress
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.config import settings
from beework.errors import ApiError
from beework.events import emit_event
from beework.model_secrets import decrypt_model_api_key
from beework.models import Membership, User, utc_now
from beework.models.login_policy import TenantLoginPolicy, UserMfa

MIN_IDLE_MINUTES, MAX_IDLE_MINUTES = 15, 7 * 24 * 60
MIN_PASSWORD, MAX_PASSWORD = 8, 64
MIN_AGE_DAYS, MAX_AGE_DAYS = 30, 365
MAX_CIDRS = 50
MODES = ("off", "admins", "all")


@dataclass(frozen=True)
class Policy:
    enforce_sso: bool = False
    mfa_mode: str = "off"
    password_min_length: int = MIN_PASSWORD
    password_complexity: bool = False
    password_max_age_days: int | None = None
    session_idle_minutes: int | None = None
    ip_allowlist: tuple[str, ...] = ()


DEFAULT = Policy()


def policy_of(row: TenantLoginPolicy | None) -> Policy:
    if row is None:
        return DEFAULT
    return Policy(row.enforce_sso, row.mfa_mode, row.password_min_length, row.password_complexity, row.password_max_age_days, row.session_idle_minutes, tuple(row.ip_allowlist or ()))


def get_policy(db: Session, tenant_id: UUID) -> Policy:
    return policy_of(db.scalar(select(TenantLoginPolicy).where(TenantLoginPolicy.tenant_id == tenant_id)))


# -- the policy that applies to one person -----------------------------------------------------------------------


@dataclass(frozen=True)
class Effective:
    mfa_required: bool
    password_min_length: int
    password_complexity: bool
    password_max_age_days: int | None
    session_idle_minutes: int


def effective_for(db: Session, user: User) -> Effective:
    pairs = [
        (get_policy(db, m.tenant_id), m.role)
        for m in db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.status == "active"))
    ]
    ages = [p.password_max_age_days for p, _ in pairs if p.password_max_age_days]
    idles = [p.session_idle_minutes for p, _ in pairs if p.session_idle_minutes]
    return Effective(
        mfa_required=any(p.mfa_mode == "all" or (p.mfa_mode == "admins" and role == "tenant_admin") for p, role in pairs) or (user.is_platform_admin and settings.platform_admin_require_mfa),
        password_min_length=max([MIN_PASSWORD, *(p.password_min_length for p, _ in pairs)]),
        password_complexity=any(p.password_complexity for p, _ in pairs),
        password_max_age_days=min(ages) if ages else None,
        session_idle_minutes=min([settings.session_idle_minutes, *idles]),
    )


def has_mfa(db: Session, user: User) -> bool:
    row = db.get(UserMfa, user.id)
    return row is not None and row.enabled_at is not None


def aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def password_expired(db: Session, user: User, now: datetime | None = None) -> bool:
    age = effective_for(db, user).password_max_age_days
    if not age:
        return False
    since = aware(user.password_changed_at or user.created_at)
    return (now or utc_now()) - since >= timedelta(days=age)


def restriction_of(db: Session, user: User) -> str | None:
    """What a freshly signed-in session must still do before it can be used: enrol in two-step sign-in, or replace an expired password."""
    if effective_for(db, user).mfa_required and not has_mfa(db, user):
        return "mfa_enroll"
    if password_expired(db, user):
        return "password_expired"
    return None


# -- passwords ---------------------------------------------------------------------------------------------------


def check_password(password: str, *, min_length: int = MIN_PASSWORD, complexity: bool = False) -> None:
    """Refuse a password the policy does not allow (422 ``auth.password_weak`` with what is missing)."""
    problems = []
    if len(password) < min_length:
        problems.append(f"至少 {min_length} 位")
    if complexity:
        classes = sum(bool(re.search(pattern, password)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
        if classes < 3:
            problems.append("大写字母、小写字母、数字、符号中至少包含三类")
    if problems:
        raise ApiError(422, "auth.password_weak", "密码不符合要求：" + "；".join(problems))


def check_password_for_user(db: Session, user: User, password: str) -> None:
    effective = effective_for(db, user)
    check_password(password, min_length=effective.password_min_length, complexity=effective.password_complexity)


def check_password_for_tenant(db: Session, tenant_id: UUID, password: str) -> None:
    policy = get_policy(db, tenant_id)
    check_password(password, min_length=policy.password_min_length, complexity=policy.password_complexity)


# -- IP allow-list -----------------------------------------------------------------------------------------------


def normalize_cidrs(values: list[str]) -> list[str]:
    if len(values) > MAX_CIDRS:
        raise ApiError(422, "login_policy.invalid", f"IP 白名单最多 {MAX_CIDRS} 条")
    out = []
    for raw in values:
        try:
            out.append(str(ipaddress.ip_network(raw.strip(), strict=False)))
        except ValueError:
            raise ApiError(422, "login_policy.invalid", f"“{raw}”不是有效的 IP 或 CIDR（如 203.0.113.0/24）") from None
    return list(dict.fromkeys(out))


def ip_allowed(allowlist: tuple[str, ...] | list[str], ip: str | None) -> bool:
    if not allowlist:
        return True
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(block, strict=False) for block in allowlist)


def refuse_ip(db: Session, tenant_id: UUID, ip: str | None) -> None:
    """403 for a request from outside the tenant's allow-list; tells the tenant's notification rules, at most once in ten minutes per address."""
    from beework.models.webhooks import DomainEvent

    horizon = utc_now() - timedelta(minutes=10)
    recent = db.scalars(select(DomainEvent).where(DomainEvent.tenant_id == tenant_id, DomainEvent.type == "security.event", DomainEvent.created_at >= horizon))
    if not any(e.payload.get("kind") == "ip_denied" and e.payload.get("ip") == (ip or "") for e in recent):
        emit_event(db, tenant_id, "security.event", {"kind": "ip_denied", "ip": ip or ""})
        db.commit()
    raise ApiError(403, "auth.ip_denied", "当前网络不在企业允许的 IP 范围内")


# -- the second step of signing in -------------------------------------------------------------------------------


MFA_TOKEN_MINUTES = 5


def _mfa_key() -> str:
    import hashlib

    return hashlib.sha256(f"mfa:{settings.auth_secret}".encode()).hexdigest()


def issue_mfa_token(user_id: UUID) -> str:
    now = int(utc_now().timestamp())
    return jwt.encode({"typ": "mfa", "sub": str(user_id), "iat": now, "exp": now + MFA_TOKEN_MINUTES * 60, "jti": secrets.token_urlsafe(8)}, _mfa_key(), algorithm="HS256")


def read_mfa_token(token: str) -> UUID:
    try:
        claims = jwt.decode(token, _mfa_key(), algorithms=["HS256"])
        if claims.get("typ") != "mfa":
            raise jwt.InvalidTokenError
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise ApiError(401, "auth.mfa_token_invalid", "验证已过期，请重新输入密码") from None


def mfa_secret(row: UserMfa) -> str:
    return decrypt_model_api_key(row.secret_encrypted)
