"""Cross-device task protocol service (T-188/SV-01, PLAN 3.2 and 3.4).

One place owns the task state machine, submission (idempotent, one target device), delivery, the device's result
protocol and the queue expiry. Every state change is written together with its audit event in one transaction, and the
device is acknowledged only after that transaction committed.

What this module does NOT own: device licences and certificates (T-203/BC-01-A), the effective policy and the
pre-execution checks (BC-01-B / WB-04), and the confirmation credential itself (SV-02). The device channel token below
is the minimal stand-in for the channel authentication until BC-01-A delivers mTLS.
"""

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework.api.common import lock_tenant
from beework.api.conventions import ApiError
from beework.models import AuditEvent, Membership, User, utc_now
from beework.models.cross_end import TaskAuditLink
from beework.models.device_tasks import DeviceTask, DeviceTaskEvent, WorkbenchDevice
from beework.models.devices import DeviceCertificate
from beework.schemas.device_tasks import (
    DeviceEntry,
    DeviceEventRequest,
    DispatchAction,
    DispatchMessage,
    EventAck,
    EventEntry,
    StateInfo,
    StateMachineResponse,
    TaskDetail,
    TaskEntry,
    TaskSubmitRequest,
)
from beework.worker.queue import job_handler

PROTOCOL_VERSION = "1"
STATE_MACHINE_VERSION = "1"

# P-04: how long a task may wait in the queue. Proposed value, pending product confirmation (PLAN section 11).
QUEUE_TTL = timedelta(hours=72)
ONLINE_WINDOW = timedelta(seconds=45)  # a device is online when it was seen this recently
TOUCH_INTERVAL = timedelta(seconds=15)  # presence writes are throttled to one per interval

STATES: dict[str, tuple[str, bool]] = {  # key -> (label, terminal)
    "submitted": ("已提交", False),
    "queued": ("已排队", False),
    "dispatched": ("已下发", False),
    "running": ("执行中", False),
    "awaiting_confirmation": ("待确认", False),
    "succeeded": ("成功", True),
    "failed": ("失败", True),
    "needs_review": ("待核对", True),  # automation stops here; the manual conclusion is a later delivery
    "rejected": ("已拒绝", True),
    "cancelled": ("已取消", True),
    "expired": ("已过期", True),
}
TRANSITIONS: dict[str, list[str]] = {
    "submitted": ["dispatched", "cancelled", "expired"],
    "queued": ["dispatched", "cancelled", "expired"],
    "dispatched": ["running", "awaiting_confirmation", "succeeded", "failed", "needs_review", "rejected"],
    "awaiting_confirmation": ["running", "failed", "needs_review", "rejected"],
    "running": ["succeeded", "failed", "needs_review"],
    "succeeded": [],
    "failed": [],
    "needs_review": [],
    "rejected": [],
    "cancelled": [],
    "expired": [],
}
ACTIVE = ("submitted", "queued", "dispatched", "running", "awaiting_confirmation")
WAITING = ("submitted", "queued")  # not delivered yet: the only states that can be cancelled or expire

EVENT_TARGETS = {"started": "running", "confirmation_required": "awaiting_confirmation"}
OUTCOME_STATUS = {"success": "succeeded", "failed": "failed", "needs_review": "needs_review", "rejected": "rejected"}
EVENT_AUDIT = {"started": "device_task.started", "confirmation_required": "device_task.confirmation_required"}
OUTCOME_AUDIT = {
    "success": "device_task.result_recorded",
    "failed": "device_task.result_recorded",
    "needs_review": "device_task.needs_review",
    "rejected": "device_task.rejected",
}


# -- helpers -------------------------------------------------------------------------------------


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _digest(value: object) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def action_digest(device_id: UUID, kind: str, params: dict) -> str:
    """Digest of the target device, the action kind and its normalized parameters; SV-02 binds confirmations to it."""
    return _digest({"device_id": str(device_id), "kind": kind, "params": params})


def _audit(
    db: Session, tenant_id: UUID, actor_user_id: UUID | None, action: str, *, result: str = "success", link: bool = True, **details
) -> None:
    """Write one audit event. An event of an existing task of this tenant is also linked to it in the same transaction, so the
    merged task audit of SV-02 carries the real state events and not only what a client reports (052 F03)."""
    audit = AuditEvent(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        result=result,
        details={key: str(value) for key, value in details.items() if value is not None},
    )
    db.add(audit)
    task_id = details.get("task_id")
    if not link or task_id is None:
        return
    owner = db.scalar(select(DeviceTask.user_id).where(DeviceTask.tenant_id == tenant_id, DeviceTask.id == task_id))
    if owner is None:
        return
    db.flush()
    attempt = details.get("attempt")
    db.add(
        TaskAuditLink(
            tenant_id=tenant_id, task_id=task_id, owner_user_id=owner, audit_event_id=audit.id, correlation_id=str(task_id),
            source="server", stage=action, attempt=int(attempt) if attempt is not None else None,
        )
    )


def _move(task: DeviceTask, new_status: str) -> None:
    if new_status not in TRANSITIONS[task.status]:
        raise ApiError(
            409,
            "device_task.invalid_transition",
            f"任务当前为「{STATES[task.status][0]}」，不能转为「{STATES[new_status][0]}」",
        )
    task.status = new_status


def state_machine() -> StateMachineResponse:
    return StateMachineResponse(
        version=STATE_MACHINE_VERSION,
        protocol_version=PROTOCOL_VERSION,
        states=[StateInfo(key=key, label=label, terminal=terminal) for key, (label, terminal) in STATES.items()],
        transitions=TRANSITIONS,
    )


def is_online(device: WorkbenchDevice, now: datetime) -> bool:
    seen = _aware(device.last_seen_at)
    return device.status == "active" and seen is not None and now - seen <= ONLINE_WINDOW


def to_entry(task: DeviceTask) -> TaskEntry:
    return TaskEntry(
        id=task.id,
        device_id=task.device_id,
        source=task.source,
        kind=task.kind,
        params=task.params,
        confirm_level=task.confirm_level,
        status=task.status,
        status_label=STATES[task.status][0],
        attempt=task.attempt,
        device_seq=task.device_seq,
        action_digest=task.action_digest,
        state_machine_version=task.state_machine_version,
        created_at=_aware(task.created_at),
        expires_at=_aware(task.expires_at),
        dispatched_at=_aware(task.dispatched_at),
        started_at=_aware(task.started_at),
        finished_at=_aware(task.finished_at),
        outcome=task.outcome,
        result=task.result,
        reason=task.reason,
    )


def to_detail(db: Session, task: DeviceTask) -> TaskDetail:
    events = db.scalars(
        select(DeviceTaskEvent)
        .where(DeviceTaskEvent.task_id == task.id)
        .order_by(DeviceTaskEvent.attempt, DeviceTaskEvent.seq)
    ).all()
    return TaskDetail(
        **to_entry(task).model_dump(),
        events=[
            EventEntry(
                attempt=e.attempt,
                seq=e.seq,
                type=e.type,
                payload=e.payload,
                terminal=e.terminal,
                created_at=_aware(e.created_at),
            )
            for e in events
        ],
    )


def dispatch_message(task: DeviceTask) -> DispatchMessage:
    return DispatchMessage(
        type="task.dispatch",
        protocol_version=PROTOCOL_VERSION,
        task_id=task.id,
        attempt=task.attempt,
        device_seq=task.device_seq,
        action=DispatchAction(kind=task.kind, params=task.params),
        confirm_level=task.confirm_level,
        action_digest=task.action_digest,
        correlation_id=task.id,  # SV-02 replaces this with its own correlation id
        submitted_at=_aware(task.created_at),
        expires_at=_aware(task.expires_at),
    )


# -- devices (the minimal reference; BC-01-A owns licences and certificates) ---------------------------


def new_token() -> str:
    return "bwd_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # 256 random bits, so an unsalted SHA-256 is enough and lets the token be looked up directly.
    return hashlib.sha256(token.encode()).hexdigest()


def bearer_token(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    return value.strip() or None if scheme.lower() == "bearer" else None


def register_device(
    db: Session, *, tenant_id: UUID, user_id: UUID, name: str, actor_user_id: UUID | None = None
) -> tuple[WorkbenchDevice, str]:
    """Add a device and return it with its channel token (shown once). The caller commits."""
    token = new_token()
    device = WorkbenchDevice(tenant_id=tenant_id, user_id=user_id, name=name, token_hash=hash_token(token))
    db.add(device)
    db.flush()
    _audit(db, tenant_id, actor_user_id or user_id, "device_task.device_registered", device_id=device.id, name=name)
    return device, token


def rotate_device_token(db: Session, device: WorkbenchDevice, actor_user_id: UUID | None = None) -> str:
    if device.status != "active":
        raise ApiError(409, "device_task.device_revoked", "设备已吊销")
    token = new_token()
    device.token_hash = hash_token(token)
    _audit(db, device.tenant_id, actor_user_id or device.user_id, "device_task.device_token_rotated", device_id=device.id)
    db.flush()
    return token


def revoke_device(db: Session, device: WorkbenchDevice, actor_user_id: UUID | None = None, now: datetime | None = None) -> int:
    """Revoke a device and close its open tasks; returns how many. Nothing that may have started is run again.

    Waiting tasks are cancelled; delivered tasks that have not started are rejected; a task already running goes to
    needs-review because the action may have taken effect. The caller commits.
    """
    now = now or utc_now()
    if device.status == "revoked":
        return 0
    device.status, device.token_hash, device.revoked_at = "revoked", None, now
    _audit(db, device.tenant_id, actor_user_id, "device_task.device_revoked", device_id=device.id)
    tasks = db.scalars(
        select(DeviceTask)
        .where(DeviceTask.device_id == device.id, DeviceTask.tenant_id == device.tenant_id, DeviceTask.status.in_(ACTIVE))
        .order_by(DeviceTask.device_seq)
        .with_for_update()
    ).all()
    for task in tasks:
        if task.status in WAITING:
            target, action = "cancelled", "device_task.cancelled"
        elif task.status == "running":
            target, action = "needs_review", "device_task.needs_review"
        else:
            target, action = "rejected", "device_task.rejected"
        _move(task, target)
        task.finished_at, task.reason = now, "设备已吊销"
        _audit(db, task.tenant_id, actor_user_id, action, task_id=task.id, device_id=device.id, cause="device_revoked", status=target)
    db.flush()
    return len(tasks)


def authenticate_device(db: Session, token: str | None) -> WorkbenchDevice:
    unauthorized = ApiError(401, "device.unauthorized", "设备令牌缺失或已失效")
    if not token:
        raise unauthorized
    device = db.scalar(select(WorkbenchDevice).where(WorkbenchDevice.token_hash == hash_token(token)))
    if device is None or device.status != "active":
        raise unauthorized
    current = _current_grant(db, device.id)
    if current is None or current.status != "active" or current.token_hash != device.token_hash:
        raise unauthorized
    return device


def record_channel_closed(db: Session, device_id: UUID) -> None:
    """Audit the end of an open channel whose grant ended (revoked device, rotated token, suspended owner), with the times that M6 asks to
    archive: the revocation time, the close time and the seconds between them (server side of P-01a / the signal the client acts on)."""
    row = db.scalar(select(WorkbenchDevice).where(WorkbenchDevice.id == device_id).execution_options(populate_existing=True))
    if row is None:
        db.rollback()
        return
    closed_at = utc_now()
    details: dict[str, object] = {"device_id": row.id, "closed_at": closed_at.isoformat(), "cause": "grant_ended"}
    revoked_at = _aware(row.revoked_at)
    if row.status == "revoked" and revoked_at is not None:
        details.update(cause="device_revoked", revoked_at=revoked_at.isoformat(), stop_seconds=f"{(closed_at - revoked_at).total_seconds():.3f}")
    _audit(db, row.tenant_id, None, "device_task.channel_closed", **details)
    db.commit()


def channel_valid(db: Session, device_id: UUID, token_hash: str | None) -> bool:
    """Whether a device that opened a channel may keep it: still active, token not rotated and its owner still an active member."""
    # Read the columns from the database every time. ``Session.get`` would answer from the identity map, and after a
    # commit (``expire_on_commit=False``) the session holds the old device row, so a revocation would never be seen.
    row = _current_grant(db, device_id)
    db.rollback()  # do not keep a transaction open between the polls of an idle channel
    return row is not None and row.status == "active" and row.token_hash == token_hash


def _current_grant(db: Session, device_id: UUID):
    """The device's status and token hash, but only while its owner still has an active membership in the tenant."""
    return db.execute(
        select(WorkbenchDevice.status, WorkbenchDevice.token_hash).where(
            WorkbenchDevice.id == device_id,
            exists().where(
                Membership.tenant_id == WorkbenchDevice.tenant_id,
                Membership.user_id == WorkbenchDevice.user_id,
                Membership.status == "active",
                User.id == Membership.user_id,
                User.is_active.is_(True),
            ),
            ~exists().where(
                DeviceCertificate.id == WorkbenchDevice.id,
                DeviceCertificate.tenant_id == WorkbenchDevice.tenant_id,
                (DeviceCertificate.status != "active") | (DeviceCertificate.not_after <= utc_now()),
            ),
        )
    ).one_or_none()


def require_active_owner(
    db: Session, device: WorkbenchDevice, *, authenticated_token_hash: str | None = None,
) -> None:
    """Re-check the current grant whenever a task is delivered or a result recorded (F01).

    The handshake check is not enough for a channel that stays open: a member suspended or removed afterwards, or a
    device revoked afterwards, must get nothing more and be able to change nothing. Reads the database, not the
    (possibly stale) device object.
    """
    row = _current_grant(db, device.id)
    token_hash = authenticated_token_hash if authenticated_token_hash is not None else device.token_hash
    if row is None or row.status != "active" or row.token_hash != token_hash:
        raise ApiError(401, "device.unauthorized", "设备令牌缺失或已失效")


def touch(db: Session, device: WorkbenchDevice, now: datetime | None = None, *, force: bool = False) -> None:
    now = now or utc_now()
    seen = _aware(device.last_seen_at)
    if force or seen is None or now - seen >= TOUCH_INTERVAL:
        device.last_seen_at = now
        db.commit()


def list_devices(db: Session, membership: Membership, now: datetime | None = None) -> list[DeviceEntry]:
    now = now or utc_now()
    devices = db.scalars(
        select(WorkbenchDevice)
        .where(
            WorkbenchDevice.tenant_id == membership.tenant_id,
            WorkbenchDevice.user_id == membership.user_id,
            WorkbenchDevice.status == "active",
        )
        .order_by(WorkbenchDevice.name, WorkbenchDevice.id)
    ).all()
    return [
        DeviceEntry(
            id=d.id, name=d.name, status=d.status, online=is_online(d, now), last_seen_at=_aware(d.last_seen_at)
        )
        for d in devices
    ]


# -- submission (portal and Workbench) -----------------------------------------------------------


def _find_by_key(db: Session, tenant_id: UUID, user_id: UUID, key: str) -> DeviceTask | None:
    return db.scalar(
        select(DeviceTask).where(
            DeviceTask.tenant_id == tenant_id, DeviceTask.user_id == user_id, DeviceTask.idempotency_key == key
        )
    )


def _reject_submit(db: Session, membership: Membership, status: int, code: str, detail: str, **details) -> None:
    _audit(db, membership.tenant_id, membership.user_id, "device_task.submit_rejected", result="failure", code=code, **details)
    db.commit()
    raise ApiError(status, code, detail)


def _replay(db: Session, membership: Membership, existing: DeviceTask, request_digest: str) -> DeviceTask:
    if existing.request_digest != request_digest:
        _reject_submit(
            db, membership, 409, "device_task.idempotency_conflict", "同一幂等键已用于另一个不同的任务",
            task_id=existing.id, idempotency_key=existing.idempotency_key,
        )
    return existing


def submit_task(
    db: Session, membership: Membership, payload: TaskSubmitRequest, now: datetime | None = None
) -> tuple[DeviceTask, bool]:
    """Create a task for one of the caller's own devices; returns ``(task, created)``.

    The same ``idempotency_key`` from the same tenant and user returns the same task. A device that is offline
    makes the task ``queued``; otherwise it is ``submitted``. Both are delivered in submission order.
    """
    now = now or utc_now()
    tenant_id, user_id = membership.tenant_id, membership.user_id
    action = payload.action
    a_digest = action_digest(payload.device_id, action.kind, action.params)
    r_digest = _digest({"action": a_digest, "confirm_level": payload.confirm_level})

    existing = _find_by_key(db, tenant_id, user_id, payload.idempotency_key)
    if existing is not None:
        return _replay(db, membership, existing, r_digest), False
    if payload.confirm_level == "L3":  # confirmation level L3 goes beyond any authorization: never dispatched
        _reject_submit(
            db, membership, 422, "device_task.confirm_level_denied", "确认级别 L3 的动作超出授权，不予派发",
            device_id=payload.device_id, kind=action.kind,
        )
    lock_tenant(db, tenant_id)
    device = db.scalar(select(WorkbenchDevice).where(WorkbenchDevice.id == payload.device_id).with_for_update())
    if device is None or device.tenant_id != tenant_id:  # another tenant's device is indistinguishable from none
        _reject_submit(db, membership, 404, "device_task.device_not_found", "未找到指定设备", device_id=payload.device_id)
    if device.user_id != user_id:
        _reject_submit(db, membership, 403, "device_task.device_not_owned", "只能向自己名下的设备派活", device_id=device.id)
    if device.status != "active":
        _reject_submit(db, membership, 409, "device_task.device_revoked", "设备已吊销，不能派活", device_id=device.id)
    existing = _find_by_key(db, tenant_id, user_id, payload.idempotency_key)  # a concurrent twin may have won the lock
    if existing is not None:
        return _replay(db, membership, existing, r_digest), False

    online = is_online(device, now)
    device.next_seq += 1
    task = DeviceTask(
        tenant_id=tenant_id,
        user_id=user_id,
        source=payload.source,
        device_id=device.id,
        device_seq=device.next_seq,
        status="submitted" if online else "queued",
        state_machine_version=STATE_MACHINE_VERSION,
        attempt=1,
        kind=action.kind,
        params=action.params,
        confirm_level=payload.confirm_level,
        action_digest=a_digest,
        request_digest=r_digest,
        idempotency_key=payload.idempotency_key,
        expires_at=now + QUEUE_TTL,
    )
    try:
        with db.begin_nested():
            db.add(task)
            db.flush()
    except IntegrityError:  # the same key was committed by a request on another device between the two lookups
        db.rollback()
        existing = _find_by_key(db, tenant_id, user_id, payload.idempotency_key)
        if existing is None:
            raise
        return _replay(db, membership, existing, r_digest), False
    common = {"task_id": task.id, "device_id": device.id, "correlation_id": task.id}
    _audit(
        db, tenant_id, user_id, "device_task.submitted",
        source=task.source, kind=task.kind, confirm_level=task.confirm_level, status=task.status, device_seq=task.device_seq,
        **common,
    )
    if not online:
        _audit(db, tenant_id, user_id, "device_task.queued", **common)
    db.commit()
    return task, True


def get_own_task(db: Session, membership: Membership, task_id: UUID, *, lock: bool = False) -> DeviceTask:
    statement = select(DeviceTask).where(
        DeviceTask.id == task_id, DeviceTask.tenant_id == membership.tenant_id, DeviceTask.user_id == membership.user_id
    )
    task = db.scalar(statement.with_for_update() if lock else statement)
    if task is None:  # other people's and other tenants' tasks are not distinguishable from missing ones
        raise ApiError(404, "device_task.not_found", "未找到指定任务")
    return task


def cancel_task(db: Session, membership: Membership, task_id: UUID, now: datetime | None = None) -> DeviceTask:
    """Cancel a task that was not delivered yet. A delivered task may already be running, so it cannot be cancelled."""
    now = now or utc_now()
    task = get_own_task(db, membership, task_id, lock=True)
    if task.status == "cancelled":
        return task
    if task.status not in WAITING:
        raise ApiError(409, "device_task.not_cancellable", f"任务已「{STATES[task.status][0]}」，不能取消")
    _move(task, "cancelled")
    task.finished_at, task.reason = now, "提交人取消"
    _audit(db, task.tenant_id, membership.user_id, "device_task.cancelled", task_id=task.id, device_id=task.device_id, cause="submitter")
    db.commit()
    return task


# -- queue expiry and delivery -------------------------------------------------------------------


def expire_due(db: Session, now: datetime | None = None, device_id: UUID | None = None, batch: int = 200) -> int:
    """Expire waiting tasks past their validity (P-04): they are never delivered. Commits; returns how many."""
    now = now or utc_now()
    total = 0
    for _ in range(10):
        statement = select(DeviceTask).where(DeviceTask.status.in_(WAITING), DeviceTask.expires_at <= now)
        if device_id is not None:
            statement = statement.where(DeviceTask.device_id == device_id)
        rows = db.scalars(
            statement.order_by(DeviceTask.expires_at, DeviceTask.id).limit(batch).with_for_update(skip_locked=True)
        ).all()
        for task in rows:
            _move(task, "expired")
            task.finished_at, task.reason = now, "排队超过有效期"
            _audit(db, task.tenant_id, None, "device_task.expired", task_id=task.id, device_id=task.device_id)
        db.commit()
        total += len(rows)
        if len(rows) < batch:
            break
    return total


@job_handler("device_tasks.expire")
def expire_job(db: Session, _payload: dict) -> None:
    expire_due(db)


def _dispatch_policy(db: Session, device: WorkbenchDevice) -> tuple[dict, int] | None:
    from beework import workbench_policy

    # The Workbench handshake only provisions certificate-backed devices.
    certificate_id = db.scalar(select(DeviceCertificate.id).where(
        DeviceCertificate.id == device.id, DeviceCertificate.tenant_id == device.tenant_id,
    ))
    if certificate_id is None:
        return None
    document, version, _ = workbench_policy.effective(db, device.tenant_id, device.id, device.user_id)
    return document, version


def deliver_pending(
    db: Session, device: WorkbenchDevice, after_seq: int = 0, limit: int = 50, now: datetime | None = None,
    *, authenticated_token_hash: str | None = None,
) -> list[DispatchMessage]:
    """The unacknowledged downlink of a device, oldest first. ``after_seq`` is the device's last_ack_seq.

    Waiting tasks become ``dispatched`` here; tasks already delivered are sent again unchanged (same attempt): a
    reconnect never opens another attempt. Expired tasks are not delivered.
    """
    now = now or utc_now()
    lock_tenant(db, device.tenant_id)
    require_active_owner(db, device, authenticated_token_hash=authenticated_token_hash)
    expire_due(db, now, device_id=device.id)
    rows = db.scalars(
        select(DeviceTask)
        .where(
            DeviceTask.tenant_id == device.tenant_id,
            DeviceTask.device_id == device.id,
            DeviceTask.device_seq > after_seq,
            DeviceTask.status.in_(ACTIVE),
        )
        .order_by(DeviceTask.device_seq)
        .limit(limit)
        .with_for_update()
    ).all()
    from beework import workbench_policy

    current = _dispatch_policy(db, device) if rows else None
    messages = []
    for task in rows:
        if current is not None:
            document, version = current
            reason = workbench_policy.allows(document, task.kind, task.params, task.confirm_level)
            if reason is not None:
                workbench_policy.close_for_policy(db, task, actor_user_id=None, version=version, reason=reason)
                continue
        if task.status in WAITING:
            _move(task, "dispatched")
            task.dispatched_at = now
            _audit(
                db, task.tenant_id, device.user_id, "device_task.dispatched",
                task_id=task.id, device_id=device.id, attempt=task.attempt, device_seq=task.device_seq, correlation_id=task.id,
            )
        messages.append(dispatch_message(task))
    db.commit()
    return messages


# -- the device's result protocol ----------------------------------------------------------------


def _reject_event(db: Session, device: WorkbenchDevice, task_id: UUID, body: DeviceEventRequest, status: int, code: str, detail: str, **extra) -> None:
    _audit(
        db, device.tenant_id, device.user_id, "device_task.event_rejected", result="failure",
        link=extra.get("reason") != "device_mismatch",  # a device that is not the task's target never writes into that task's audit
        task_id=task_id, device_id=device.id, attempt=body.attempt, seq=body.seq, type=body.type, code=code, **extra,
    )
    db.commit()
    raise ApiError(status, code, detail)


def record_event(
    db: Session, device: WorkbenchDevice, task_id: UUID, body: DeviceEventRequest, now: datetime | None = None,
    *, authenticated_token_hash: str | None = None, _retried: bool = False,
) -> EventAck:
    """Accept one event of the device. The returned acknowledgement is sent only after the commit.

    Ownership first: tenant, target device, task, then attempt. Events are deduplicated by (task, attempt, seq): the
    same payload returns the original acknowledgement, a different payload is refused and logged. A terminal result is
    accepted once per (task, attempt): repeating it, even with a new seq, returns the original acknowledgement and
    changes nothing; a different terminal is refused and logged.
    """
    now = now or utc_now()
    lock_tenant(db, device.tenant_id)
    require_active_owner(db, device, authenticated_token_hash=authenticated_token_hash)
    task = db.scalar(
        select(DeviceTask).where(DeviceTask.id == task_id, DeviceTask.tenant_id == device.tenant_id).with_for_update()
    )
    if task is None or task.device_id != device.id:
        _reject_event(
            db, device, task_id, body, 404, "device_task.not_found", "未找到指定任务",
            reason="not_found" if task is None else "device_mismatch",
        )
    if body.attempt != task.attempt:
        _reject_event(
            db, device, task_id, body, 409, "device_task.attempt_mismatch", "事件的 attempt 与任务不一致",
            expected_attempt=task.attempt,
        )
    digest = _digest({"type": body.type, "outcome": body.outcome, "payload": body.payload, "reason": body.reason})
    same_key = db.scalar(
        select(DeviceTaskEvent).where(
            DeviceTaskEvent.task_id == task.id, DeviceTaskEvent.attempt == body.attempt, DeviceTaskEvent.seq == body.seq
        )
    )
    if same_key is not None:
        if same_key.digest == digest:
            return EventAck(**same_key.ack)
        _reject_event(db, device, task_id, body, 409, "device_task.event_conflict", "同一事件序号已记录了不同的内容")
    terminal = db.scalar(
        select(DeviceTaskEvent).where(
            DeviceTaskEvent.task_id == task.id, DeviceTaskEvent.attempt == body.attempt, DeviceTaskEvent.terminal.is_(True)
        )
    )
    if terminal is not None:
        if body.type == "result" and terminal.digest == digest:
            return EventAck(**terminal.ack)
        if body.type == "result":
            _reject_event(db, device, task_id, body, 409, "device_task.terminal_conflict", "任务已有终态，与本次回传的结果冲突")
        _reject_event(db, device, task_id, body, 409, "device_task.already_terminal", "任务已有终态，不再接收事件")

    if body.type == "progress":
        target = None
        allowed = task.status == "running"
    else:
        target = OUTCOME_STATUS[body.outcome] if body.type == "result" else EVENT_TARGETS[body.type]
        allowed = target in TRANSITIONS[task.status]
    if not allowed:
        _reject_event(
            db, device, task_id, body, 409, "device_task.invalid_transition",
            f"任务当前为「{STATES[task.status][0]}」，不接受该事件", task_status=task.status,
        )

    if body.type == "started":
        from beework import workbench_policy

        current = _dispatch_policy(db, device)
        if current is not None:
            document, version = current
            reason = workbench_policy.allows(document, task.kind, task.params, task.confirm_level)
            if reason is not None:
                workbench_policy.close_for_policy(db, task, actor_user_id=None, version=version, reason=reason)
                db.commit()
                raise ApiError(403, "device_task.policy_denied", "当前有效策略不允许执行该任务")

    is_result = body.type == "result"
    event = DeviceTaskEvent(
        tenant_id=task.tenant_id, task_id=task.id, attempt=body.attempt, seq=body.seq, type=body.type,
        payload=body.payload, digest=digest, terminal=is_result,
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:  # a twin of this event was committed first: look again, it is now a replay or a conflict
        db.rollback()
        if _retried:
            raise
        return record_event(db, device, task_id, body, now, authenticated_token_hash=authenticated_token_hash, _retried=True)

    if target is not None:
        _move(task, target)
    if body.type == "started" and task.started_at is None:
        task.started_at = now
    if is_result:
        task.outcome, task.result, task.reason = body.outcome, body.payload, body.reason
        task.finished_at, task.terminal_digest = now, digest
    ack = EventAck(
        protocol_version=PROTOCOL_VERSION, task_id=task.id, attempt=body.attempt, seq=body.seq, status=task.status, terminal=is_result
    )
    event.ack = ack.model_dump(mode="json")
    action = OUTCOME_AUDIT[body.outcome] if is_result else EVENT_AUDIT.get(body.type)
    if action is not None:  # progress events are high volume: stored, not audited one by one
        _audit(
            db, task.tenant_id, device.user_id, action,
            task_id=task.id, device_id=device.id, attempt=body.attempt, seq=body.seq, outcome=body.outcome,
            status=task.status, correlation_id=task.id,
        )
    db.commit()
    return ack
