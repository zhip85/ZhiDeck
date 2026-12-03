"""White-label custom domains (T-124, PRD 3.14.1).

A tenant on a plan / add-on that includes ``custom_domain`` binds one host name. The binding stays ``pending`` until the
name resolves to this deployment (checked against ``CUSTOM_DOMAIN_TARGET``). The ingress asks
``/api/v1/public/custom-domain/ask`` before issuing an on-demand certificate, so only active bindings get a certificate.
"""

import ipaddress
import re
import secrets
import socket
from datetime import UTC, datetime
from urllib.parse import urlsplit

import dns.exception
import dns.resolver
from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.api.conventions import check_row_version
from beework.auth import require_csrf, require_tenant_roles
from beework.config import settings
from beework.custom_domain_service import active_tenant_for_host, host_of_header
from beework.db import get_db
from beework.entitlements import ensure_entitlement, has_entitlement
from beework.errors import ApiError
from beework.models import AuditEvent, Membership, TenantCustomDomain, User
from beework.rbac import require_tenant_permission
from beework.schemas.custom_domains import CustomDomainResponse, CustomDomainWriteRequest

router = APIRouter()

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"^(?:{_LABEL}\.)+[a-z]{{2,63}}$")


def _actor(db: Session, membership: Membership) -> str:
    user = db.get(User, membership.user_id)
    return (user.display_name if user else "")[:64]


def normalize_domain(raw: str) -> str:
    value = raw.strip().lower().rstrip(".")
    if not value:
        raise ApiError(422, "custom_domain.invalid", "请填写域名")
    if "/" in value or "@" in value or ":" in value or " " in value:
        raise ApiError(422, "custom_domain.invalid", "只需填写域名，不要包含协议、端口或路径")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ApiError(422, "custom_domain.invalid", "请填写域名而不是 IP 地址")
    if len(value) > 253 or not _DOMAIN.fullmatch(value):
        raise ApiError(422, "custom_domain.invalid", "域名格式不正确")
    platform_host = (urlsplit(settings.app_origin).hostname or "").lower()
    if platform_host and (value == platform_host or value.endswith("." + platform_host)):
        raise ApiError(422, "custom_domain.invalid", "该域名属于平台本身，请使用企业自己的域名")
    target_host = (urlsplit(f"//{settings.custom_domain_target.strip()}").hostname or "").lower()
    api_host = (urlsplit(settings.public_api_url or "").hostname or "").lower()
    if value in {host for host in (target_host, api_host) if host}:
        raise ApiError(422, "custom_domain.invalid", "该域名是部署入口，请使用企业自己的域名")
    return value


def _response(row: TenantCustomDomain) -> CustomDomainResponse:
    return CustomDomainResponse(
        domain=row.domain,
        status="active" if row.status == "active" else "pending",
        verification_token=row.verification_token,
        dns_record_name=_verification_name(row.domain),
        dns_target=settings.custom_domain_target.strip(),
        verified_at=row.verified_at,
        certificate_expires_at=row.certificate_expires_at,
        row_version=row.row_version,
    )


def _verification_name(domain: str) -> str:
    return f"_beework-verification.{domain}"


def _resolve_txt(hostname: str) -> set[str]:
    try:
        answers = dns.resolver.resolve(hostname, "TXT", lifetime=5)
    except dns.exception.DNSException:
        return set()
    values: set[str] = set()
    for answer in answers:
        try:
            values.add(b"".join(answer.strings).decode("utf-8"))
        except (AttributeError, UnicodeDecodeError):
            values.add(answer.to_text().strip('"'))
    return values


def _resolve_addresses(hostname: str) -> set[str]:
    try:
        return {
            str(ipaddress.ip_address(info[4][0].split("%")[0]))
            for info in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        }
    except OSError as exc:
        raise ApiError(409, "custom_domain.dns_unresolved", f"域名 {hostname} 无法解析") from exc


@router.get("/tenant/custom-domain", response_model=CustomDomainResponse | None)
def get_custom_domain(
    membership: Membership = Depends(require_tenant_permission("settings:view")),
    db: Session = Depends(get_db),
) -> CustomDomainResponse | None:
    ensure_entitlement(db, membership.tenant_id, "custom_domain")  # T-124 CR-09: same gate as PUT / verify
    row = db.scalar(select(TenantCustomDomain).where(TenantCustomDomain.tenant_id == membership.tenant_id))
    return _response(row) if row is not None else None


@router.put("/tenant/custom-domain", response_model=CustomDomainResponse)
def set_custom_domain(
    payload: CustomDomainWriteRequest,
    membership: Membership = Depends(require_tenant_roles("tenant_admin")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> CustomDomainResponse:
    ensure_entitlement(db, membership.tenant_id, "custom_domain")
    domain = normalize_domain(payload.domain)
    row = db.scalar(select(TenantCustomDomain).where(TenantCustomDomain.tenant_id == membership.tenant_id))
    if row is not None:
        if payload.row_version is None:
            raise ApiError(422, "conflict.row_version_required", "更新自定义域名需要提供 row_version")
        check_row_version(row, payload.row_version, db)
    taken = db.scalar(
        select(TenantCustomDomain).where(
            TenantCustomDomain.domain == domain,
            TenantCustomDomain.tenant_id != membership.tenant_id,
        )
    )
    if taken is not None:
        raise ApiError(409, "custom_domain.taken", "该域名已被其他企业绑定")
    if row is None:
        row = TenantCustomDomain(
            tenant_id=membership.tenant_id,
            domain=domain,
            status="pending",
            verification_token=secrets.token_urlsafe(24),
        )
        db.add(row)
    else:
        if row.domain != domain:
            row.status, row.verified_at, row.certificate_expires_at = "pending", None, None
            row.verification_token = secrets.token_urlsafe(24)  # a TXT record proves one name, not the next one
        row.domain = domain
    row.updated_by = _actor(db, membership)
    row.row_version = (row.row_version or 0) + 1 if row.id is not None else 1
    db.add(
        AuditEvent(
            tenant_id=membership.tenant_id,
            actor_user_id=membership.user_id,
            action="tenant.custom_domain_updated",
            details={"domain": domain},
        )
    )
    db.commit()
    return _response(row)


@router.post("/tenant/custom-domain/verify", response_model=CustomDomainResponse)
def verify_custom_domain(
    membership: Membership = Depends(require_tenant_roles("tenant_admin")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> CustomDomainResponse:
    ensure_entitlement(db, membership.tenant_id, "custom_domain")
    row = db.scalar(select(TenantCustomDomain).where(TenantCustomDomain.tenant_id == membership.tenant_id))
    if row is None:
        raise ApiError(404, "not_found", "尚未绑定自定义域名")
    target = settings.custom_domain_target.strip()
    if not target:
        raise ApiError(409, "custom_domain.target_not_configured", "部署未配置 CUSTOM_DOMAIN_TARGET，暂时无法验证")
    domain_addresses = _resolve_addresses(row.domain)
    target_addresses = _resolve_addresses(target)
    if not domain_addresses & target_addresses:
        raise ApiError(
            409,
            "custom_domain.dns_mismatch",
            f"域名尚未指向 {target}，请先配置 DNS 后再验证",
        )
    txt_name = _verification_name(row.domain)
    if row.verification_token not in _resolve_txt(txt_name):
        raise ApiError(
            409,
            "custom_domain.txt_missing",
            f"未找到 TXT 记录 {txt_name}，请添加后再验证",
        )
    row.status, row.verified_at = "active", datetime.now(UTC)
    row.updated_by = _actor(db, membership)
    row.row_version += 1
    db.add(
        AuditEvent(
            tenant_id=membership.tenant_id,
            actor_user_id=membership.user_id,
            action="tenant.custom_domain_verified",
            details={"domain": row.domain},
        )
    )
    db.commit()
    return _response(row)


@router.delete("/tenant/custom-domain", status_code=status.HTTP_204_NO_CONTENT)
def remove_custom_domain(
    membership: Membership = Depends(require_tenant_roles("tenant_admin")),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> Response:
    row = db.scalar(select(TenantCustomDomain).where(TenantCustomDomain.tenant_id == membership.tenant_id))
    if row is not None:
        domain = row.domain
        db.delete(row)
        db.add(
            AuditEvent(
                tenant_id=membership.tenant_id,
                actor_user_id=membership.user_id,
                action="tenant.custom_domain_removed",
                details={"domain": domain},
            )
        )
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/public/custom-domain/context", include_in_schema=False)
def custom_domain_context(request: Request, db: Session = Depends(get_db)) -> Response:
    """The SPA asks this on boot so a white-label host opens the right tenant without a workspace switch."""
    host = host_of_header(request.headers.get("host"))
    tenant_id = active_tenant_for_host(db, host)
    if tenant_id is None:
        return Response(status_code=404)
    return JSONResponse({"tenant_id": str(tenant_id), "domain": host or ""})


@router.get("/public/custom-domain/ask", include_in_schema=False)
def ask_ingress(domain: str = Query(min_length=1, max_length=253), db: Session = Depends(get_db)) -> Response:
    """Caddy / cert-manager on-demand TLS: only an active, still-entitled binding may receive a certificate."""
    try:
        normalized = normalize_domain(domain)
    except ApiError:
        return Response(status_code=404)
    row = db.scalar(
        select(TenantCustomDomain).where(
            TenantCustomDomain.domain == normalized,
            TenantCustomDomain.status == "active",
        )
    )
    if row is None or not has_entitlement(db, row.tenant_id, "custom_domain"):
        return Response(status_code=404)
    return Response(status_code=204)
