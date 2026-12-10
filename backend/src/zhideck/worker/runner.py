import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sqlalchemy.orm import Session

from zhideck import (
    approvals as _approvals,  # noqa: F401  (registers approvals.apply / approvals.sweep)
)
from zhideck import (
    assistant_oc as _assistant_oc,  # noqa: F401  (registers the assistant.oc_change approval action)
)
from zhideck import (
    assistant_publish as _assistant_publish,  # noqa: F401  (registers the assistant.publish approval action)
)
from zhideck import (
    channel_publish as _channel_publish,  # noqa: F401  (registers the channel.publish approval action)
)
from zhideck import (
    conversation_quality as _conversation_quality,  # noqa: F401  (registers conversations.score and its conversation-ended hook)
)
from zhideck import (
    device_task_service as _device_task_service,  # noqa: F401  (registers device_tasks.expire)
)
from zhideck import (
    documents as _documents,  # noqa: F401  (registers knowledge.*_document jobs and hooks)
)
from zhideck import evaluations as _evaluations  # noqa: F401  (registers the evaluations.run job)
from zhideck import events as _events  # noqa: F401  (registers events.dispatch)
from zhideck import (
    faqs as _faqs,  # noqa: F401  (registers knowledge.*_faq jobs and hooks)
)
from zhideck import (
    gateway_sync as _gateway_sync,  # noqa: F401  (registers the gateway.* jobs)
)
from zhideck import health_probe as _health_probe  # noqa: F401  (registers probe.run)
from zhideck import key_rotation as _key_rotation  # noqa: F401  (registers the kms.* jobs)
from zhideck import knowledge as _knowledge  # noqa: F401  (registers knowledge.* jobs)
from zhideck import logging_setup, metrics
from zhideck import mail as _mail  # noqa: F401  (registers the mail.send job)
from zhideck import (
    memory_jobs as _memory_jobs,  # noqa: F401  (registers memory.* jobs and the conversation-ended hook)
)
from zhideck import (
    notifications as _notifications,  # noqa: F401  (registers the approval notifier)
)
from zhideck import recovery as _recovery  # noqa: F401  (registers recovery.rebuild_external)
from zhideck import skill_service as _skill_service  # noqa: F401  (registers skills.security_check)
from zhideck import (
    tenant_lifecycle as _tenant_lifecycle,  # noqa: F401  (registers tenants.auto_lifecycle and the gateway access hooks)
)
from zhideck import tenant_provisioning as _tenant_provisioning  # noqa: F401
from zhideck import (
    test_cases as _test_cases,  # noqa: F401  (registers the testcases.run job)
)
from zhideck import usage as _usage  # noqa: F401  (registers usage.sync and usage.month_rollover)
from zhideck import (
    webhooks as _webhooks,  # noqa: F401  (registers webhooks.deliver and the Webhook subscriber)
)
from zhideck.config import settings
from zhideck.db import SessionLocal
from zhideck.governance import (
    tenant as _tenant_pii,  # noqa: F401  (registers the tenant.pii_rules approval action)
)
from zhideck.governance import (
    tenant_glossary as _tenant_glossary,  # noqa: F401  (registers the tenant.glossary approval action)
)
from zhideck.runtime import jobs as _runtime_jobs  # noqa: F401  (registers runtime.execute)
from zhideck.worker.queue import claim_jobs, execute_job, reclaim_expired_jobs
from zhideck.worker.scheduler import enqueue_scheduled_jobs

logger = logging.getLogger(__name__)

SCHEDULE_INTERVAL_SECONDS = 60.0
MAX_ERROR_BACKOFF_SECONDS = 30.0


def run_once(
    worker_id: str,
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    schedule: bool = True,
    batch_size: int = 10,
) -> int:
    """Reclaim stale locks, enqueue due scheduled jobs, then claim and run one batch."""
    with session_factory() as db:
        reclaim_expired_jobs(db)
        if schedule:
            enqueue_scheduled_jobs(db)
        job_ids = [job.id for job in claim_jobs(db, worker_id, limit=batch_size)]
        db.commit()
    for job_id in job_ids:
        with session_factory() as db:
            execute_job(db, job_id)
    return len(job_ids)


class _MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path != "/metrics" or not settings.metrics_enabled:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if settings.metrics_token and self.headers.get("Authorization") != f"Bearer {settings.metrics_token}":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = metrics.render().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:  # scrapes are not worth a log line
        return


def start_metrics_server(port: int) -> ThreadingHTTPServer | None:
    """Serve /metrics for the Worker process on a background thread (0 disables it)."""
    if port <= 0 or not settings.metrics_enabled:
        return None
    server = ThreadingHTTPServer(("0.0.0.0", port), _MetricsHandler)  # noqa: S104 - bind inside the container; publish deliberately
    threading.Thread(target=server.serve_forever, name="metrics", daemon=True).start()
    return server


def main() -> None:
    logging_setup.configure_logging(os.getenv("LOG_LEVEL"))
    metrics.BUILD_INFO.set(time.time(), service="worker")
    start_metrics_server(settings.worker_metrics_port)
    worker_id = os.getenv("WORKER_ID", f"{socket.gethostname()}-{os.getpid()}")
    poll_seconds = float(os.getenv("WORKER_POLL_SECONDS", "1"))
    last_schedule = float("-inf")
    failures = 0
    while True:
        try:
            schedule = time.monotonic() - last_schedule >= SCHEDULE_INTERVAL_SECONDS
            claimed = run_once(worker_id, schedule=schedule)
            if schedule:
                last_schedule = time.monotonic()
            failures = 0
            if claimed:
                continue  # drain the queue before sleeping
        except Exception:
            # A database or scheduling hiccup must not kill the worker process.
            failures += 1
            logger.exception("Worker loop failed (%s consecutive)", failures)
            time.sleep(min(poll_seconds * 2**failures, MAX_ERROR_BACKOFF_SECONDS))
            continue
        time.sleep(poll_seconds)
