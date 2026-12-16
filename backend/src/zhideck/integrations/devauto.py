from uuid import UUID

import httpx
from pydantic import ValidationError

from zhideck.config import settings
from zhideck.schemas.devauto import DevAutoSnapshot


class DevAutoUnavailable(Exception):
    pass


def read_overview(tenant_id: UUID) -> DevAutoSnapshot:
    # The URL and sole tenant UUID are supplied by the deployment, never by a caller.
    if tenant_id != settings.devauto_tenant_id or not settings.devauto_snapshot_url:
        raise DevAutoUnavailable
    try:
        with httpx.stream(
            "GET", settings.devauto_snapshot_url, timeout=3, follow_redirects=False, trust_env=False,
        ) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > 128 * 1024:
                    raise DevAutoUnavailable
        snapshot = DevAutoSnapshot.model_validate_json(body)
    except (httpx.HTTPError, ValidationError, ValueError):
        raise DevAutoUnavailable from None
    if snapshot.tenant_id != tenant_id:
        raise DevAutoUnavailable
    return snapshot
