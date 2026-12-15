"""Server-side client for the ToA 08-D metrics contract."""

from datetime import datetime
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from pydantic import TypeAdapter, ValidationError

from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.schemas.app_management import ToABindingCredentials, ToAMetric

_TENANT_BINDINGS = TypeAdapter(dict[UUID, ToABindingCredentials])


def configured_binding(tenant_id: UUID, *, required: bool) -> ToABindingCredentials | None:
    raw = settings.toa_tenant_bindings.get_secret_value()
    try:
        binding = _TENANT_BINDINGS.validate_json(raw).get(tenant_id) if raw else None
    except ValidationError:
        raise ApiError(503, "toa.binding_config_invalid", "ToA 机构授权配置无效，请联系部署管理员") from None
    if binding is None:
        if required:
            raise ApiError(409, "toa.binding_unconfigured", "尚未配置此企业的 ToA 机构授权，请联系部署管理员")
        return None

    # The unrestricted metrics scope proves the credential works for the whole institution.
    month = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")
    scope = query_metrics(binding.institution_id, binding.service_bearer.get_secret_value(), "usage", {"month": month})["scope"]
    if scope.get("team_id") is not None or scope.get("agent_id") is not None:
        raise ApiError(409, "toa.binding_scope_invalid", "ToA 机构授权需要覆盖整个机构")
    return binding


def query_metrics(
    institution_id: str, bearer: str, metric: ToAMetric, filters: dict[str, str],
) -> dict:
    if not settings.toa_base_url:
        raise ApiError(503, "toa.service_unconfigured", "ToA 服务地址未配置")
    try:
        base_url = httpx.URL(settings.toa_base_url.rstrip("/"))
        if (
            not base_url.host or base_url.userinfo or base_url.query or base_url.fragment
            or (base_url.scheme != "https" and not (settings.environment == "development" and base_url.scheme == "http"))
        ):
            raise ApiError(503, "toa.service_unconfigured", "ToA 服务地址无效")
        endpoint = f"{base_url}/v1/ops/{quote(institution_id, safe='')}/metrics/{metric}"
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            response = client.get(endpoint, params=filters, headers={"Authorization": f"Bearer {bearer}"})
        if response.status_code == 404:
            raise ApiError(404, "toa.scope_not_found", "未找到指定的 ToA 查询范围")
        if response.status_code == 422:
            raise ApiError(422, "toa.invalid_query", "ToA 指标查询参数无效")
        response.raise_for_status()
        result = response.json()
        scope = result.get("scope") if isinstance(result, dict) else None
        if not isinstance(scope, dict) or scope.get("org_id") != institution_id or not isinstance(result.get("months"), list):
            raise ValueError("invalid metrics response")
        return result
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
        raise ApiError(502, "toa.upstream_error", "无法读取 ToA 指标，请检查机构授权与服务状态") from None
