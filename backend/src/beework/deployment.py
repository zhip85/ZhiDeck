"""Deployment switches for private / single-tenant installs and the internal-network allow-list (T-124, NFR-018).

A private deployment may run with the multi-tenant and billing modules switched off. When a switch is off the relevant
HTTP routes answer 404, exactly as if the module were not installed, so a customer install never exposes platform
tenant operations or invoicing. ``INTERNAL_NETWORK_ALLOWLIST`` holds comma-separated CIDRs that tools and URL fields may
reach even though they are private / loopback / link-local addresses (LDAP and in-house tool servers).
"""

import ipaddress
from functools import lru_cache

from beework.config import settings
from beework.errors import ApiError


def multi_tenant_enabled() -> bool:
    return settings.multi_tenant_enabled


def billing_enabled() -> bool:
    return settings.billing_enabled


def mcp_stdio_enabled() -> bool:
    return settings.mcp_stdio_enabled


def deployment_capabilities() -> dict[str, bool]:
    """Switches the console needs to hide unavailable modules (exposed on ``/auth/me``)."""
    return {
        "multi_tenant": multi_tenant_enabled(),
        "billing": billing_enabled(),
        "mcp_stdio": mcp_stdio_enabled(),
    }


@lru_cache(maxsize=1)
def _allowlist(configured: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for raw in configured.replace(";", ",").split(","):
        value = raw.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError as exc:  # pragma: no cover - configuration errors surface at startup via config validation
            raise ValueError(f"INTERNAL_NETWORK_ALLOWLIST 包含无效网段：{value}") from exc
    return tuple(networks)


def internal_allowlist() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """The explicitly configured internal networks; empty means none (the public-only default)."""
    return _allowlist(settings.internal_network_allowlist)


def address_is_allowed_internal(address: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Whether an otherwise-forbidden private address is explicitly whitelisted for private deployment use."""
    networks = internal_allowlist()
    if not networks:
        return False
    parsed = address if isinstance(address, ipaddress.IPv4Address | ipaddress.IPv6Address) else ipaddress.ip_address(str(address).split("%")[0])
    return any(parsed in network for network in networks)


def _module_unavailable(module: str) -> ApiError:
    return ApiError(404, "not_found", f"当前部署未启用{module}模块")


def require_multi_tenant() -> None:
    """Route dependency: hide the platform tenant module in a single-tenant (private) deployment."""
    if not multi_tenant_enabled():
        raise _module_unavailable("多租户")


def require_billing() -> None:
    """Route dependency: hide plans, subscriptions and billing in a deployment without billing."""
    if not billing_enabled():
        raise _module_unavailable("计费")
