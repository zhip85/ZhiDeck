"""Public tenant subdomains reserved by the platform (T-100).

Validate at the API boundary as well as when generating suggested identifiers;
database uniqueness remains the authority for concurrent creation.
"""

import re

RESERVED_SUBDOMAINS = frozenset({
    "www", "api", "admin", "app", "auth", "login", "logout", "platform",
    "portal", "console", "static", "assets", "cdn", "mail", "smtp", "support",
    "help", "status", "docs", "billing", "beework",
})


def validate_subdomain(value: str) -> str:
    """Accept canonical DNS labels only; never silently redirect an existing identifier."""
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])", value):
        raise ValueError("企业标识应为 3–63 位小写字母、数字或连字符，不能以连字符开头或结尾")
    if value in RESERVED_SUBDOMAINS:
        raise ValueError("该工作区标识为平台保留名称，请使用其他企业标识")
    return value
