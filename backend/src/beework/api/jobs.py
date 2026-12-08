import json
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import mail as mail_service
from beework.api.conventions import (
    ApiError,
    Page,
    Pagination,
    get_pagination,
    paginate,
    require_platform_admin,
)
from beework.auth import require_csrf
from beework.db import get_db
from beework.model_secrets import seal
from beework.models import AuditEvent, Membership, User
from beework.models.jobs import Job
from beework.models.mail import MailDelivery, MailSetting
from beework.rbac import require_tenant_permission
from beework.schemas.jobs import JobFailureCode, JobResponse
from beework.schemas.mail import (
    MailDeliveryResponse,
    MailSettingsResponse,
    MailSettingsWrite,
    MailTestRequest,
    MailTestResponse,
)
from beework.worker.events import stream_run_events
from beework.worker.queue import retry_job

router = APIRouter(tags=["jobs"])


def _job_response(job: Job) -> JobResponse:
    # Historical failures carry free text. Compare known worker messages without returning any of that text.
    failure_code: JobFailureCode | None = None
    if job.last_error is not None:
        if job.last_error == "Worker lock timed out; job returned to queue":
            failure_code = "worker_timeout"
        elif job.last_error == f"No handler registered for {job.kind}":
            failure_code = "handler_missing"
        elif job.status == "dead":
            failure_code = "attempts_exhausted" if job.attempts >= job.max_attempts else "job_stopped"
        else:
            failure_code = "attempt_failed"
    return JobResponse(
        id=job.id, kind=job.kind, tenant_id=job.tenant_id, status=job.status,
        attempts=job.attempts, max_attempts=job.max_attempts, run_after=job.run_after,
        locked_at=job.locked_at, created_at=job.created_at, finished_at=job.finished_at,
        failure_code=failure_code,
    )


@router.get("/platform/jobs", response_model=Page[JobResponse])
def list_jobs(
    status: str | None = Query(default=None, max_length=64, description="One status, or several separated by commas"),
    kind: str | None = Query(default=None, max_length=120),
    pagination: Pagination = Depends(get_pagination),
    _user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[JobResponse]:
    statement = select(Job)
    statuses = [value for value in (status or "").split(",") if value]
    if statuses:
        statement = statement.where(Job.status.in_(statuses))
    if kind:
        statement = statement.where(Job.kind == kind)
    items, total = paginate(db, statement.order_by(Job.created_at.desc(), Job.id), pagination)
    return Page[JobResponse](items=[_job_response(job) for job in items], total=total, limit=pagination.limit, offset=pagination.offset)


@router.post("/platform/jobs/{job_id}/retry", response_model=JobResponse)
def retry_platform_job(
    job_id: UUID,
    _csrf: None = Depends(require_csrf),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> JobResponse:
    job = db.get(Job, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到指定任务")
    try:
        retry_job(db, job)
    except ValueError as exc:
        raise ApiError(409, "job.not_retryable", str(exc)) from exc
    db.add(AuditEvent(actor_user_id=user.id, action="job.retried", details={"job_id": str(job.id)}))
    db.commit()
    return _job_response(job)


@router.get("/platform/mail/deliveries", response_model=Page[MailDeliveryResponse])
def list_mail_deliveries(
    status_filter: str | None = Query(default=None, alias="status", max_length=12),
    template: str | None = Query(default=None, max_length=64),
    pagination: Pagination = Depends(get_pagination),
    _user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> Page[MailDeliveryResponse]:
    """Mail delivery records (T-008): recipients are masked, bodies never enter the database."""
    statement = select(MailDelivery)
    if status_filter:
        statement = statement.where(MailDelivery.status == status_filter)
    if template:
        statement = statement.where(MailDelivery.template == template)
    items, total = paginate(
        db, statement.order_by(MailDelivery.created_at.desc(), MailDelivery.id), pagination
    )
    return Page[MailDeliveryResponse](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get("/runs/{run_id}/events")
def get_run_events(
    run_id: UUID,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    membership: Membership = Depends(require_tenant_permission("assistants:view")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE replay + live stream of a run's events.

    The run must belong to the caller's tenant and to an assistant the caller may see; anything
    else is a 404 so run IDs cannot be probed. ``POST /assistants/{id}/runs`` publishes the first
    event (``queued``) in the transaction that creates the run.
    """
    from beework.api.runs import _load_run

    _load_run(db, membership, run_id)
    bind = db.get_bind()

    def sse():
        # The request-scoped session may be closed before streaming starts or while
        # it is still running, so the stream owns its session.
        with Session(bind=bind) as stream_db:
            for event in stream_run_events(stream_db, run_id, after_seq, heartbeat=True):
                if event is None:
                    yield ": keepalive\n\n"
                    continue
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event["type"] == "confirmation_required":
                    return

    return StreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _settings_response(db: Session) -> MailSettingsResponse:
    config = mail_service.effective_config(db)
    row = db.get(MailSetting, "platform")
    editor = db.get(User, row.updated_by) if row and row.updated_by else None
    return MailSettingsResponse(
        source=config.source, transport=config.transport, host=config.host, port=config.port, username=config.username,
        has_password=bool(config.password), use_tls=config.use_tls, use_ssl=config.use_ssl, mail_from=config.mail_from,
        updated_at=row.updated_at if row else None, updated_by_name=editor.display_name if editor else None,
    )


@router.get("/platform/mail/settings", response_model=MailSettingsResponse)
def get_mail_settings(_user: User = Depends(require_platform_admin), db: Session = Depends(get_db)) -> MailSettingsResponse:
    return _settings_response(db)


def _problem(body: MailSettingsWrite) -> str | None:
    return mail_service.validate_config(
        transport=body.transport, host=body.host.strip(), port=body.port, username=body.username.strip(),
        use_tls=body.use_tls, use_ssl=body.use_ssl, mail_from=body.mail_from,
    )


@router.put("/platform/mail/settings", response_model=MailSettingsResponse)
def save_mail_settings(
    body: MailSettingsWrite,
    _csrf: None = Depends(require_csrf),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> MailSettingsResponse:
    problem = _problem(body)
    if problem:
        raise ApiError(422, "mail.settings_invalid", problem)
    row = db.get(MailSetting, "platform")
    if row is None:
        row = MailSetting(key="platform")
        db.add(row)
        db.flush()
        if body.password is None and not body.clear_password:
            # First save: carry the environment password over so switching to console settings does not silently drop it.
            body.password = mail_service.environment_config().password or None
    row.transport, row.host, row.port = body.transport, body.host.strip(), body.port
    row.username, row.use_tls, row.use_ssl, row.mail_from = body.username.strip(), body.use_tls, body.use_ssl, body.mail_from.strip()
    if body.clear_password or not row.username:
        row.password_encrypted = None
    elif body.password:
        row.password_encrypted = seal(row, body.password)
    row.updated_by = user.id
    row.updated_at = datetime.now(UTC)
    db.add(AuditEvent(
        actor_user_id=user.id, action="mail_settings.updated",
        details={"transport": row.transport, "host": row.host, "port": str(row.port), "username": row.username, "mail_from": row.mail_from},
    ))
    db.commit()
    return _settings_response(db)


@router.post("/platform/mail/test", response_model=MailTestResponse)
def send_test_mail(
    body: MailTestRequest,
    _csrf: None = Depends(require_csrf),
    user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> MailTestResponse:
    """Send one test mail now, with the saved settings or with unsaved ones from the form. Never queued, never stored."""
    recipient = (body.to or user.email).strip()
    if "@" not in recipient:
        raise ApiError(422, "mail.recipient_invalid", "请填写有效的收件邮箱")
    saved = mail_service.effective_config(db)
    if body.settings is None:
        config = saved
    else:
        problem = _problem(body.settings)
        if problem:
            raise ApiError(422, "mail.settings_invalid", problem)
        draft = body.settings
        password = saved.password if draft.password is None and not draft.clear_password else (draft.password or "")
        config = mail_service.MailConfig(
            transport=draft.transport, host=draft.host.strip(), port=draft.port, username=draft.username.strip(),
            password=password if draft.username.strip() else "", use_tls=draft.use_tls, use_ssl=draft.use_ssl,
            mail_from=draft.mail_from.strip(), source="draft",
        )
    error: str | None = None
    try:
        subject, text, html = mail_service.render_mail(
            "generic_notification", "zh-CN",
            {"title": "BeeWork 测试邮件", "message": "收到这封邮件，说明平台的邮件服务配置可以正常发送。", "link": ""},
        )
        (mail_service._transport or mail_service.build_transport(config)).send(
            from_addr=config.mail_from, to_addr=recipient, subject=subject, body_text=text, body_html=html
        )
    except Exception as exc:  # the code is safe to show; provider messages can carry hosts or addresses
        error = mail_service.failure_code(exc)
    db.add(AuditEvent(
        actor_user_id=user.id, action="mail.test_sent",
        details={"recipient": mail_service.mask_email(recipient), "ok": "true" if error is None else "false", "error": error or ""},
    ))
    db.commit()
    return MailTestResponse(ok=error is None, error=error, recipient_masked=mail_service.mask_email(recipient))
