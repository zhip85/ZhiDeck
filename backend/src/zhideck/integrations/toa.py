"""Server-side client for ToA institution APIs."""

from urllib.parse import quote

import httpx

from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.schemas.app_management import ToAMetric
from zhideck.schemas.toa_operations import ToAOperation


def _get(institution_id: str, bearer: str, path: str, params: dict[str, str] | None = None) -> httpx.Response:
    if not settings.toa_base_url:
        raise ApiError(503, "toa.service_unconfigured", "ToA 服务地址未配置")
    base_url = httpx.URL(settings.toa_base_url.rstrip("/"))
    if (
        not base_url.host or base_url.userinfo or base_url.query or base_url.fragment
        or (base_url.scheme != "https" and not (settings.environment == "development" and base_url.scheme == "http"))
    ):
        raise ApiError(503, "toa.service_unconfigured", "ToA 服务地址无效")
    endpoint = f"{base_url}/v1/ops/{quote(institution_id, safe='')}/{path}"
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        return client.get(endpoint, params=params, headers={"Authorization": f"Bearer {bearer}"})


def query_metrics(
    institution_id: str, bearer: str, metric: ToAMetric, filters: dict[str, str],
) -> dict:
    try:
        response = _get(institution_id, bearer, f"metrics/{metric}", filters)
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


def query_operation(institution_id: str, bearer: str, operation_id: str) -> ToAOperation:
    try:
        response = _get(institution_id, bearer, f"operations/{operation_id}")
        if response.status_code == 404:
            raise ApiError(404, "toa.operation_not_found", "未找到该 ToA 操作")
        response.raise_for_status()
        result = ToAOperation.model_validate_json(response.content)
        if result.operation_id != operation_id:
            raise ValueError("mismatched operation ID")
        return result
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
        raise ApiError(502, "toa.upstream_error", "无法读取 ToA 操作记录，请重试") from None
