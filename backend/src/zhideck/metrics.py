"""Prometheus metrics without a client library (T-123).

Counters, gauges and histograms live in process memory; ``render()`` produces the Prometheus text format. The API and
the Worker are separate processes and each exposes its own endpoint — Prometheus sums them.

Cardinality rules: labels are route *templates* (never raw paths), status *classes*, dependency and job kinds. A tenant
id is only used as a label for the first ``metrics_tenant_label_limit`` tenants seen by the process; the rest are folded
into ``other`` (their detail stays in the logs).
"""
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx

from zhideck.config import settings

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
_LOCK = threading.Lock()
_REGISTRY: list["_Metric"] = []


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(names: tuple[str, ...], values: tuple[str, ...], extra: str = "") -> str:
    pairs = [f'{name}="{_escape(value)}"' for name, value in zip(names, values, strict=True)]
    if extra:
        pairs.append(extra)
    return "{" + ",".join(pairs) + "}" if pairs else ""


class _Metric:
    kind = ""

    def __init__(self, name: str, help_text: str, labelnames: tuple[str, ...] = ()) -> None:
        self.name, self.help, self.labelnames = name, help_text, labelnames
        self._values: dict[tuple[str, ...], object] = {}
        _REGISTRY.append(self)

    def _key(self, labels: dict[str, str]) -> tuple[str, ...]:
        if set(labels) != set(self.labelnames):
            raise ValueError(f"{self.name} expects labels {self.labelnames}, got {tuple(labels)}")
        return tuple(str(labels[name]) for name in self.labelnames)

    def reset(self) -> None:
        with _LOCK:
            self._values.clear()

    def samples(self) -> list[str]:  # pragma: no cover - overridden
        raise NotImplementedError

    def render(self) -> list[str]:
        with _LOCK:
            body = self.samples()
        if not body:
            return []
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.kind}", *body]


class Counter(_Metric):
    kind = "counter"

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = self._key(labels)
        with _LOCK:
            self._values[key] = float(self._values.get(key, 0.0)) + amount  # type: ignore[arg-type]

    def samples(self) -> list[str]:
        return [f"{self.name}{_labels(self.labelnames, key)} {value}" for key, value in sorted(self._values.items())]


class Gauge(_Metric):
    kind = "gauge"

    def set(self, value: float, **labels: str) -> None:
        key = self._key(labels)
        with _LOCK:
            self._values[key] = float(value)

    def samples(self) -> list[str]:
        return [f"{self.name}{_labels(self.labelnames, key)} {value}" for key, value in sorted(self._values.items())]


class Histogram(_Metric):
    kind = "histogram"

    def __init__(
        self, name: str, help_text: str, labelnames: tuple[str, ...] = (), buckets: tuple[float, ...] = DEFAULT_BUCKETS
    ) -> None:
        super().__init__(name, help_text, labelnames)
        self.buckets = tuple(sorted(buckets))

    def observe(self, value: float, **labels: str) -> None:
        key = self._key(labels)
        with _LOCK:
            state = self._values.get(key)
            if state is None:
                state = {"buckets": [0] * len(self.buckets), "sum": 0.0, "count": 0}
                self._values[key] = state
            for index, bound in enumerate(self.buckets):
                if value <= bound:
                    state["buckets"][index] += 1  # type: ignore[index]
            state["sum"] += value  # type: ignore[operator]
            state["count"] += 1  # type: ignore[operator]

    def samples(self) -> list[str]:
        lines: list[str] = []
        for key, state in sorted(self._values.items()):
            for bound, count in zip(self.buckets, state["buckets"], strict=True):  # type: ignore[index]
                lines.append(f"{self.name}_bucket{_labels(self.labelnames, key, f'le=\"{bound}\"')} {count}")
            lines.append(f"{self.name}_bucket{_labels(self.labelnames, key, 'le=\"+Inf\"')} {state['count']}")  # type: ignore[index]
            lines.append(f"{self.name}_sum{_labels(self.labelnames, key)} {state['sum']}")  # type: ignore[index]
            lines.append(f"{self.name}_count{_labels(self.labelnames, key)} {state['count']}")  # type: ignore[index]
        return lines


def render() -> str:
    lines: list[str] = []
    for metric in _REGISTRY:
        lines.extend(metric.render())
    return "\n".join(lines) + "\n"


HTTP_REQUESTS = Counter("beework_http_requests_total", "HTTP requests by route template and status class.", ("method", "route", "status_class"))
HTTP_LATENCY = Histogram("beework_http_request_duration_seconds", "HTTP request latency by route template.", ("route",))
HTTP_TENANT_REQUESTS = Counter(
    "beework_http_tenant_requests_total", "HTTP requests per tenant (low-cardinality: overflow tenants are 'other').", ("tenant", "status_class")
)
JOBS = Counter("beework_worker_jobs_total", "Worker jobs finished, by kind and outcome.", ("kind", "outcome"))
JOB_LATENCY = Histogram("beework_worker_job_duration_seconds", "Worker job run time by kind.", ("kind",))
QUEUE_DEPTH = Gauge("beework_queue_jobs", "Jobs in the queue by status (collected at scrape time).", ("status",))
QUEUE_OLDEST = Gauge("beework_queue_oldest_ready_age_seconds", "Age of the oldest job that is ready to run (collected at scrape time).")
DEPENDENCY_CALLS = Counter("beework_dependency_calls_total", "Outgoing calls to external dependencies.", ("dependency", "outcome"))
DEPENDENCY_LATENCY = Histogram("beework_dependency_call_duration_seconds", "Outgoing call latency per dependency.", ("dependency",))
FIRST_TOKEN = Histogram(
    "beework_model_first_token_seconds", "Time from run start to the first streamed model token.", (), (0.1, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0)
)
BUILD_INFO = Gauge("beework_process_start_time_seconds", "Unix time the process started.", ("service",))

_tenants: set[str] = set()


def tenant_label(tenant_id: object | None) -> str:
    """The metric label for a tenant: its id while under the cap, otherwise ``other``."""
    if tenant_id is None:
        return "none"
    value = str(tenant_id)
    with _LOCK:
        if value in _tenants:
            return value
        if len(_tenants) < settings.metrics_tenant_label_limit:
            _tenants.add(value)
            return value
    return "other"


def status_class(status: int) -> str:
    return f"{status // 100}xx"


def record_http(method: str, route: str, status: int, seconds: float, tenant_id: object | None) -> None:
    HTTP_REQUESTS.inc(method=method, route=route, status_class=status_class(status))
    HTTP_LATENCY.observe(seconds, route=route)
    if tenant_id is not None:
        HTTP_TENANT_REQUESTS.inc(tenant=tenant_label(tenant_id), status_class=status_class(status))


def record_job(kind: str, outcome: str, seconds: float) -> None:
    JOBS.inc(kind=kind, outcome=outcome)
    JOB_LATENCY.observe(seconds, kind=kind)


@contextmanager
def dependency_call(name: str) -> Iterator[None]:
    started = time.monotonic()
    outcome = "ok"
    try:
        yield
    except BaseException:
        outcome = "error"
        raise
    finally:
        DEPENDENCY_CALLS.inc(dependency=name, outcome=outcome)
        DEPENDENCY_LATENCY.observe(time.monotonic() - started, dependency=name)


class MeteredTransport(httpx.BaseTransport):
    """Wraps an httpx transport so every call to a dependency is counted and timed (5xx counts as an error)."""

    def __init__(self, name: str, inner: httpx.BaseTransport | None = None) -> None:
        self.name = name
        self.inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        started = time.monotonic()
        outcome = "error"
        try:
            response = self.inner.handle_request(request)
            outcome = "error" if response.status_code >= 500 else "ok"
            return response
        finally:
            DEPENDENCY_CALLS.inc(dependency=self.name, outcome=outcome)
            DEPENDENCY_LATENCY.observe(time.monotonic() - started, dependency=self.name)

    def close(self) -> None:
        self.inner.close()


def metered(name: str, transport: httpx.BaseTransport | None = None) -> httpx.BaseTransport:
    return MeteredTransport(name, transport)


def collect_queue(db) -> None:
    """Refresh the queue gauges from the jobs table. Called at scrape time by the API process only."""
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from zhideck.models.jobs import Job

    now = datetime.now(UTC)
    counts = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    for state in ("queued", "running", "dead", "failed"):
        QUEUE_DEPTH.set(counts.get(state, 0), status=state)
    oldest = db.scalar(select(func.min(Job.run_after)).where(Job.status == "queued", Job.run_after <= now))
    if oldest is not None and oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=UTC)
    QUEUE_OLDEST.set(max(0.0, (now - oldest).total_seconds()) if oldest else 0.0)
