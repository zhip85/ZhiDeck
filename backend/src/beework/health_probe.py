"""Synthetic health probes (T-123): the Worker checks each dependency every five minutes and stores the result.

Each probe is a real call (a query, a ping, the dependency's own health endpoint) and records only ok / latency / the
error *class* — never the exception text. Results back the availability figure of T-103 and the top-bar region state.
A dependency that is not configured is not probed (it would only ever fail).

Not covered yet: a full user journey (sign in, send a message to a test assistant) — see docs/observability.md.
"""
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import redis
from sqlalchemy import Integer, cast, delete, func, select, text
from sqlalchemy.orm import Session

from beework import metrics
from beework.config import settings
from beework.integrations.knowledge_engine import engine_configured, open_engine
from beework.integrations.langfuse import check_langfuse, langfuse_configured
from beework.models.health import HealthProbe
from beework.worker.queue import job_handler

logger = logging.getLogger(__name__)
RETENTION = timedelta(days=30)
PROBE_RESULT = metrics.Gauge("beework_probe_up", "Last synthetic probe result (1 ok, 0 failed).", ("check",))


def _postgres(db: Session) -> None:
    db.execute(text("SELECT 1"))


def _valkey(_db: Session) -> None:
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=3)
    try:
        client.ping()
    finally:
        client.close()


def _gateway(_db: Session) -> None:
    from beework.integrations.litellm import LiteLLMClient

    with LiteLLMClient() as client:
        client.health()


def _tracing(_db: Session) -> None:
    check_langfuse()


def _knowledge(_db: Session) -> None:
    with open_engine() as engine:
        engine.health()


def probes() -> list[tuple[str, Callable[[Session], None]]]:
    found: list[tuple[str, Callable[[Session], None]]] = [("postgres", _postgres), ("valkey", _valkey)]
    if settings.litellm_base_url and settings.litellm_master_key:
        found.append(("gateway", _gateway))
    if langfuse_configured():
        found.append(("tracing", _tracing))
    if engine_configured():
        found.append(("knowledge", _knowledge))
    return found


def run_probes(db: Session, *, now: datetime | None = None) -> list[HealthProbe]:
    current = now or datetime.now(UTC)
    results: list[HealthProbe] = []
    for name, probe in probes():
        started = time.monotonic()
        ok, detail = True, None
        try:
            probe(db)
        except Exception as exc:
            ok, detail = False, type(exc).__name__[:120]
            db.rollback()  # a failed postgres probe must not poison the session that stores the result
        latency = int((time.monotonic() - started) * 1000)
        PROBE_RESULT.set(1.0 if ok else 0.0, check=name)
        row = HealthProbe(region=settings.region, name=name, ok=ok, latency_ms=latency, detail=detail, checked_at=current)
        db.add(row)
        db.commit()  # one result at a time: a later probe's rollback must not discard an earlier result
        results.append(row)
    db.execute(delete(HealthProbe).where(HealthProbe.checked_at < current - RETENTION))
    db.commit()
    return results


def availability(db: Session, name: str, *, since: datetime, region: str | None = None) -> float | None:
    """Share of successful probes named ``name`` since ``since`` (None when there is no data yet)."""
    query = select(func.count(), func.sum(cast(HealthProbe.ok, Integer))).where(
        HealthProbe.name == name, HealthProbe.checked_at >= since, HealthProbe.region == (region or settings.region)
    )
    total, ok = db.execute(query).one()
    return None if not total else float(ok or 0) / total


@job_handler("probe.run")
def probe_run(db: Session, _payload: dict) -> None:
    run_probes(db)
