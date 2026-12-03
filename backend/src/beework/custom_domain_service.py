"""Resolve a request's host name to the tenant that white-labels it (T-124)."""

from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.models import Tenant, TenantCustomDomain


def normalize_host(host: str | None) -> str | None:
    if not host:
        return None
    host = host.strip().lower().rstrip(".")
    if not host or ":" in host or "/" in host:
        return None
    return host


def host_of_header(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = urlsplit(f"//{value}")
    except ValueError:
        return None
    return normalize_host(parsed.hostname)


def host_of_origin(origin: str | None) -> str | None:
    if not origin:
        return None
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    return normalize_host(parsed.hostname)


def active_tenant_for_host(db: Session, host: str | None) -> UUID | None:
    normalized = normalize_host(host)
    if not normalized:
        return None
    return db.scalar(
        select(TenantCustomDomain.tenant_id)
        .join(Tenant, Tenant.id == TenantCustomDomain.tenant_id)
        .where(
            TenantCustomDomain.domain == normalized,
            TenantCustomDomain.status == "active",
            Tenant.status == "active",
        )
    )


def origin_is_allowed(db: Session, origin: str | None) -> bool:
    from beework.config import settings

    if settings.origin_allowed(origin):
        return True
    return active_tenant_for_host(db, host_of_origin(origin)) is not None


def custom_domain_tenant_for_request(db: Session, request: Request) -> UUID | None:
    """The tenant whose active white-label host the request arrived on; None on the platform's own host or an unbound one.
    The ingress passes the original Host through (Caddy and the Kubernetes ingress both do)."""
    from beework.config import settings

    host = host_of_header(request.headers.get('host'))
    if host is None or host == (urlsplit(settings.app_origin).hostname or '').lower():
        return None
    return active_tenant_for_host(db, host)
