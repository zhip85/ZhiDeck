import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import psycopg
import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from zhideck import logging_setup, metrics
from zhideck.api import router as api_router
from zhideck.api.conventions import ApiError, api_error_handler, validation_error_handler
from zhideck.api.h5 import api_router as h5_api_router
from zhideck.api.h5 import page_router as h5_page_router
from zhideck.api.open_api import router as open_api_router
from zhideck.api.widget import router as widget_router
from zhideck.auth import get_current_user, migrate_session_cookies
from zhideck.config import settings
from zhideck.db import get_db
from zhideck.models import User, audit_source_ip
from zhideck.runtime.demo_graph import demo_graph

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging_setup.configure_logging()
    metrics.BUILD_INFO.set(time.time(), service="api")
    yield


app = FastAPI(
    lifespan=lifespan,
    title="BeeWork API",
    version="0.1.0",
    description="BeeWork enterprise AI platform development API",
)
app.include_router(api_router)
app.include_router(open_api_router)  # /v1: the open API, authenticated by tenant API keys
app.include_router(h5_api_router)
app.include_router(h5_page_router)  # /h5/{tenant}/{path}: the visitor-facing page of an H5 channel
app.include_router(widget_router)  # /v1/widget: the website widget, authenticated by site key + Origin
app.exception_handler(ApiError)(api_error_handler)
app.exception_handler(StarletteHTTPException)(api_error_handler)
app.exception_handler(RequestValidationError)(validation_error_handler)
app.exception_handler(Exception)(api_error_handler)


_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
        "script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'"
    ),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Finalize browser cookies and apply baseline headers. Route-specific CSP takes precedence."""
    response = await call_next(request)
    migrate_session_cookies(request, response)
    for name, value in _SECURITY_HEADERS.items():
        if name == "X-Frame-Options" and request.url.path.startswith("/h5/"):
            continue
        if name not in response.headers:
            response.headers[name] = value
    if settings.environment != "development":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.middleware("http")
async def widget_cors(request: Request, call_next):
    """CORS for the widget: only once a handler has validated the caller's Origin against the channel's allow-list."""
    response = await call_next(request)
    origin = getattr(request.state, "cors_origin", None)
    if origin and request.url.path.startswith("/v1/widget/"):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Expose-Headers"] = "Retry-After"
        response.headers.append("Vary", "Origin")
    return response


@app.middleware("http")
async def set_request_audit_context(request: Request, call_next):
    token = audit_source_ip.set(request.client.host if request.client else None)
    try:
        return await call_next(request)
    finally:
        audit_source_ip.reset(token)


_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_QUIET_PATHS = ("/metrics", "/health/live", "/health/ready")


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Outermost middleware: request id, structured context, request metrics and one access log line (T-123)."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _REQUEST_ID.match(incoming) else uuid4().hex
    context = logging_setup.start_context(request_id)
    started = time.monotonic()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        seconds = time.monotonic() - started
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        if route != "unmatched" and request.url.path.startswith("/api/v1/") and not route.startswith("/api/v1"):
            route = "/api/v1" + route  # nested routers report their path without the prefix; keep /api/v1 and /v1 apart
        tenant_id = getattr(request.state, "tenant_id", None) or context.get("tenant_id")
        if request.url.path != "/metrics":
            metrics.record_http(request.method, route, status_code, seconds, tenant_id)
        if request.url.path not in _QUIET_PATHS:
            logger.info(
                "request", extra={"method": request.method, "route": route, "status": status_code, "duration_ms": round(seconds * 1000, 1)}
            )
        logging_setup.clear_context()


class DemoRunRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class DemoRunResponse(BaseModel):
    result: str


def check_dependencies() -> dict[str, str]:
    results: dict[str, str] = {}
    try:
        with psycopg.connect(
            make_url(settings.database_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False),
            connect_timeout=3,
        ) as connection:
            connection.execute("SELECT 1")
        results["postgres"] = "ok"
    except psycopg.Error as exc:
        results["postgres"] = "unavailable"
        results["error"] = f"PostgreSQL readiness check failed: {exc}"
        return results

    try:
        client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=3)
        client.ping()
        client.close()
        results["valkey"] = "ok"
    except redis.RedisError as exc:
        results["valkey"] = "unavailable"
        results["error"] = f"Valkey readiness check failed: {exc}"
    return results


@app.get("/metrics", include_in_schema=False)
def metrics_endpoint(request: Request, db: Session = Depends(get_db)) -> PlainTextResponse:
    """Prometheus scrape target. Expose it on an internal network only; METRICS_TOKEN adds a bearer check."""
    if not settings.metrics_enabled:
        raise HTTPException(status_code=404)
    if settings.metrics_token and request.headers.get("authorization") != f"Bearer {settings.metrics_token}":
        raise HTTPException(status_code=401)
    metrics.collect_queue(db)
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")


@app.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def readiness() -> dict[str, Any]:
    dependencies = check_dependencies()
    if "error" in dependencies:
        raise HTTPException(status_code=503, detail=dependencies)
    return {"status": "ok", "dependencies": dependencies}


@app.post("/api/v1/runtime/demo", response_model=DemoRunResponse)
def run_demo(
    request: DemoRunRequest,
    _user: User = Depends(get_current_user),
) -> DemoRunResponse:
    result = demo_graph.invoke({"message": request.message})
    return DemoRunResponse(result=result["message"])
