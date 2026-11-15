import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework import logging_setup, metrics
from beework.models.jobs import Job

logger = logging.getLogger(__name__)

JobHandler = Callable[[Session, dict[str, Any]], None]
HANDLERS: dict[str, JobHandler] = {}
DEFAULT_LOCK_TIMEOUT = timedelta(minutes=15)


def job_handler(kind: str) -> Callable[[JobHandler], JobHandler]:
    def register(handler: JobHandler) -> JobHandler:
        if kind in HANDLERS:
            raise RuntimeError(f"Job handler already registered: {kind}")
        HANDLERS[kind] = handler
        return handler

    return register


def enqueue(
    db: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    tenant_id: UUID | None = None,
    idempotency_key: str | None = None,
    run_after: datetime | None = None,
    max_attempts: int = 5,
) -> Job:
    """Add a job to the caller's transaction without committing it.

    A job with an ``idempotency_key`` is inserted inside a savepoint: when another
    transaction wins the race for the same key, the existing job is returned
    instead of failing the caller's whole transaction.
    """
    if idempotency_key:
        existing = _job_by_key(db, idempotency_key)
        if existing is not None:
            return existing
    job = Job(
        kind=kind,
        payload=payload,
        tenant_id=tenant_id,
        idempotency_key=idempotency_key,
        run_after=run_after or datetime.now(UTC),
        max_attempts=max_attempts,
    )
    if not idempotency_key:
        db.add(job)
        return job
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        existing = _job_by_key(db, idempotency_key)
        if existing is None:
            raise
        return existing
    return job


def _job_by_key(db: Session, idempotency_key: str) -> Job | None:
    return db.scalar(select(Job).where(Job.idempotency_key == idempotency_key))


def reclaim_expired_jobs(
    db: Session,
    *,
    now: datetime | None = None,
    lock_timeout: timedelta = DEFAULT_LOCK_TIMEOUT,
) -> int:
    current_time = now or datetime.now(UTC)
    stale_before = current_time - lock_timeout
    stale_jobs = list(
        db.scalars(
            select(Job)
            .where(Job.status == "running", Job.locked_at.is_not(None), Job.locked_at < stale_before)
            .with_for_update(skip_locked=True)
        )
    )
    for job in stale_jobs:
        job.status = "queued"
        job.locked_by = None
        job.locked_at = None
        job.run_after = current_time
        job.last_error = "Worker lock timed out; job returned to queue"
    return len(stale_jobs)


def claim_jobs(
    db: Session,
    worker_id: str,
    *,
    limit: int = 10,
    now: datetime | None = None,
) -> list[Job]:
    current_time = now or datetime.now(UTC)
    statement: Select[tuple[Job]] = (
        select(Job)
        .where(Job.status == "queued", Job.run_after <= current_time)
        .order_by(Job.run_after, Job.created_at, Job.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    jobs = list(db.scalars(statement))
    for job in jobs:
        job.status = "running"
        job.locked_by = worker_id
        job.locked_at = current_time
        job.attempts += 1
    db.flush()
    return jobs


class PermanentJobError(Exception):
    """A failure that retrying cannot fix: the job goes dead at once instead of backing off through every attempt."""


def retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=min(30 * (2 ** max(attempts - 1, 0)), 3600))


def execute_job(db: Session, job_id: UUID, *, now: datetime | None = None) -> Job | None:
    current_time = now or datetime.now(UTC)
    job = db.get(Job, job_id)
    if job is None or job.status != "running":
        return job
    kind = job.kind  # read now: after a failed flush the instance cannot be refreshed until the session is rolled back
    handler = HANDLERS.get(job.kind)
    if handler is None:
        error = f"No handler registered for {job.kind}"
        metrics.record_job(kind, "failed", 0.0)
        _record_failure(db, job_id, error, current_time)
        return db.get(Job, job_id)
    logging_setup.clear_context()
    logging_setup.bind(tenant_id=job.tenant_id, request_id=f"job-{job_id}")
    started = time.monotonic()
    try:
        handler(db, job.payload)
        job.status = "succeeded"
        job.finished_at = current_time
        job.locked_by = None
        job.locked_at = None
        job.last_error = None
        db.commit()
        metrics.record_job(kind, "succeeded", time.monotonic() - started)
        return job
    except Exception as exc:
        db.rollback()  # first: a handler that died on a database error leaves the session unusable until this
        logger.exception("Job %s (%s) failed", job_id, kind)
        metrics.record_job(kind, "failed", time.monotonic() - started)
        _record_failure(db, job_id, str(exc), current_time, permanent=isinstance(exc, PermanentJobError))
        return db.get(Job, job_id)
    finally:
        logging_setup.clear_context()


def _record_failure(db: Session, job_id: UUID, error: str, current_time: datetime, *, permanent: bool = False) -> None:
    job = db.get(Job, job_id)
    if job is None:
        return
    job.last_error = error[:2000]
    job.locked_by = None
    job.locked_at = None
    if permanent or job.attempts >= job.max_attempts:
        job.status = "dead"
        job.finished_at = current_time
    else:
        job.run_after = current_time + retry_delay(job.attempts)
        job.status = "queued"
    db.commit()


def retry_job(db: Session, job: Job, *, now: datetime | None = None) -> Job:
    if job.status not in {"failed", "dead", "succeeded"}:
        raise ValueError("Only completed or failed jobs can be retried")
    job.status = "queued"
    job.attempts = 0
    job.run_after = now or datetime.now(UTC)
    job.locked_by = None
    job.locked_at = None
    job.finished_at = None
    job.last_error = None
    return job


@job_handler("noop.echo")
def noop_echo(_db: Session, _payload: dict[str, Any]) -> None:
    return None


PRUNE_BATCH = 1000


def prune_finished_jobs(
    db: Session,
    *,
    succeeded_days: int | None = None,
    dead_days: int | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete old finished jobs so the queue table does not grow without bound.

    Completed jobs are kept ``jobs_keep_succeeded_days`` (default 3), failed ones ``jobs_keep_dead_days`` (default 30).
    Queued and running jobs are never touched. Deletes in batches, one commit each, so a large backlog never holds a
    long transaction. Mail deliveries that point at a pruned job keep their row (the link is set to null).
    """
    from beework.config import settings

    current = now or datetime.now(UTC)
    rules = {
        "succeeded": current - timedelta(days=succeeded_days if succeeded_days is not None else settings.jobs_keep_succeeded_days),
        "dead": current - timedelta(days=dead_days if dead_days is not None else settings.jobs_keep_dead_days),
    }
    removed = {"succeeded": 0, "dead": 0}
    for state, cutoff in rules.items():
        while True:
            ids = list(
                db.scalars(
                    select(Job.id)
                    .where(Job.status == state, Job.finished_at.is_not(None), Job.finished_at < cutoff)
                    .limit(PRUNE_BATCH)
                )
            )
            if not ids:
                break
            db.execute(delete(Job).where(Job.id.in_(ids)))
            db.commit()
            removed[state] += len(ids)
    return removed
