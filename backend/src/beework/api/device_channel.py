"""The device side of the cross-device task protocol: HTTP endpoints and the WebSocket channel (T-188/SV-01).

A device authenticates with its channel token (``Authorization: Bearer``). Without a token, with a rotated one, or
after revocation, every endpoint answers 401 and the channel is refused. HTTP and WebSocket share the same service
functions, so a result is accepted, deduplicated and acknowledged identically on both.

WebSocket frames (JSON, protocol version 1). Server to device: ``hello``, ``task.dispatch``, ``sync.complete``,
``event.ack``, ``pong``, ``error``. Device to server: ``sync`` (``last_ack_seq``), ``event`` (``task_id``,
``event``), ``ping``. After ``sync`` the server also pushes tasks submitted while the channel is open.
"""

import asyncio
import json
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, Depends, Header, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from beework import cross_end_service, workbench_policy
from beework import device_task_service as service
from beework.api.common import lock_tenant
from beework.db import get_db
from beework.errors import ApiError
from beework.models import utc_now
from beework.models.device_tasks import WorkbenchDevice
from beework.schemas.device_tasks import (
    DeviceConfirmationRequest,
    DeviceConfirmationResponse,
    DeviceEventRequest,
    EventAck,
    HeartbeatResponse,
    PendingList,
)

router = APIRouter(prefix="/device", tags=["device-channel"])

PUSH_POLL_SECONDS = 1.0  # how often an open channel looks for tasks submitted after the sync
SYNC_BATCH = 100
CLOSE_UNAUTHORIZED = 4401


def current_device(
    authorization: str | None = Header(default=None), db: Session = Depends(get_db)
) -> WorkbenchDevice:
    return service.authenticate_device(db, service.bearer_token(authorization))


@router.post("/heartbeat", response_model=HeartbeatResponse)
def heartbeat(device: WorkbenchDevice = Depends(current_device), db: Session = Depends(get_db)):
    service.touch(db, device, force=True)
    return HeartbeatResponse(protocol_version=service.PROTOCOL_VERSION, device_id=device.id, server_time=utc_now())


@router.get("/tasks/pending", response_model=PendingList)
def pending_tasks(
    after_seq: int = Query(default=0, ge=0, description="the device's last_ack_seq"),
    limit: int = Query(default=50, ge=1, le=100),
    device: WorkbenchDevice = Depends(current_device),
    db: Session = Depends(get_db),
):
    service.touch(db, device)
    return PendingList(items=service.deliver_pending(db, device, after_seq, limit))


@router.post("/tasks/{task_id}/events", response_model=EventAck)
def post_event(
    task_id: UUID,
    body: DeviceEventRequest,
    device: WorkbenchDevice = Depends(current_device),
    db: Session = Depends(get_db),
):
    service.touch(db, device)
    return service.record_event(db, device, task_id, body)


@router.post("/tasks/{task_id}/confirmation", response_model=DeviceConfirmationResponse)
def task_confirmation(
    task_id: UUID,
    body: DeviceConfirmationRequest,
    authorization: str | None = Header(default=None),
    device: WorkbenchDevice = Depends(current_device),
    db: Session = Depends(get_db),
):
    # The same lock serializes certificate revocation/rotation with creation and verification of the device's voucher.
    token = service.bearer_token(authorization)
    assert token is not None  # current_device authenticated this header
    token_hash = service.hash_token(token)
    lock_tenant(db, device.tenant_id)
    service.require_active_owner(db, device, authenticated_token_hash=token_hash)
    task = cross_end_service.ensure_task_owner(db, device.tenant_id, task_id, device.user_id)
    if task.device_id != device.id:
        raise ApiError(404, "device_task.not_found", "未找到指定任务")
    policy = service.dispatch_policy(db, device)
    if policy is not None:
        document, version = policy
        denial = workbench_policy.allows(document, task.kind, task.params, task.confirm_level)
        if denial is not None:
            cross_end_service.record_task_audit(
                db, tenant_id=device.tenant_id, task_id=task_id, owner_user_id=device.user_id, actor_user_id=device.user_id,
                source="workbench", stage="confirmation_request_rejected", attempt=body.attempt, result="failure",
                extra={"reason": denial, "policy_version": str(version)},
            )
            db.commit()
            raise ApiError(403, "device_task.policy_denied", "当前有效策略不允许为该任务申请确认")
    binding = dict(
        tenant_id=device.tenant_id, user_id=device.user_id, device_id=device.id, task_id=task_id,
        attempt=body.attempt, kind=body.action.kind, params=body.action.params, target=None,
    )
    confirmation, _ = cross_end_service.create_confirmation(
        db, **binding, session_id=None, summary=task.kind, confirm_level="L2", ttl_seconds=900, source="workbench",
    )
    status = cross_end_service.effective_status(confirmation)
    if status == cross_end_service.APPROVED:
        # Creation can commit and release the tenant lock. Verify under a fresh lock and fresh grant.
        lock_tenant(db, device.tenant_id)
        service.require_active_owner(db, device, authenticated_token_hash=token_hash)
        db.refresh(confirmation)
        status = cross_end_service.effective_status(confirmation)
        if status == cross_end_service.APPROVED:
            cross_end_service.verify_voucher(db, **binding, confirmation_id=confirmation.id)
    return DeviceConfirmationResponse(confirmation_id=confirmation.id, status=status)


# -- WebSocket -----------------------------------------------------------------------------------


@router.websocket("/channel")
async def channel(websocket: WebSocket, db: Session = Depends(get_db)):
    db_lock = asyncio.Lock()  # the session is not safe for concurrent use: one database call at a time
    send_lock = asyncio.Lock()

    async def call(function, *args, **kwargs):
        async with db_lock:
            return await run_in_threadpool(function, db, *args, **kwargs)

    try:
        device = await call(service.authenticate_device, service.bearer_token(websocket.headers.get("authorization")))
    except ApiError:
        await websocket.close(code=CLOSE_UNAUTHORIZED)  # refused at the handshake
        return
    device_id, token_hash = device.id, device.token_hash
    await websocket.accept()
    closing = {"audited": False}

    async def refuse() -> None:
        """Close an open channel whose grant ended; the first close is audited with the revocation and close times (055 M6)."""
        try:
            if not closing["audited"]:
                closing["audited"] = True
                await call(service.record_channel_closed, device_id)
        finally:
            await websocket.close(code=CLOSE_UNAUTHORIZED)

    await call(service.touch, device, force=True)

    async def send(frame: dict) -> None:
        async with send_lock:
            await websocket.send_json(frame)

    async def send_error(error: ApiError, **extra) -> None:
        await send({"type": "error", "code": error.code, "detail": error.detail, "status": error.status_code, **extra})

    state = {"cursor": None}  # highest device_seq already sent on this channel; None until the device syncs

    async def push_from(cursor: int) -> int:
        while True:
            batch = await call(service.deliver_pending, device, cursor, SYNC_BATCH, authenticated_token_hash=token_hash)
            for message in batch:
                await send(message.model_dump(mode="json"))
                cursor = max(cursor, message.device_seq)
            if len(batch) < SYNC_BATCH:
                return cursor

    async def handle(frame: dict) -> None:
        kind = frame.get("type")
        if kind == "ping":
            await call(service.touch, device)
            await send({"type": "pong"})
        elif kind == "sync":
            after = frame.get("last_ack_seq", 0)
            if not isinstance(after, int) or isinstance(after, bool) or after < 0:
                await send_error(ApiError(422, "validation.invalid", "last_ack_seq：必须是不小于 0 的整数"))
                return
            await call(service.touch, device, force=True)
            state["cursor"] = await push_from(after)
            await send({"type": "sync.complete", "device_seq": state["cursor"]})
        elif kind == "event":
            try:
                task_id = UUID(str(frame.get("task_id")))
                body = DeviceEventRequest(**(frame.get("event") or {}))
            except (ValueError, TypeError, ValidationError):
                await send_error(ApiError(422, "validation.invalid", "event：任务编号或事件格式无效"))
                return
            try:
                await call(service.touch, device)
                ack = await call(service.record_event, device, task_id, body, authenticated_token_hash=token_hash)
            except ApiError as error:
                if error.status_code == 401:  # the grant ended while the channel was open: close, do not answer
                    raise
                await send_error(error, task_id=str(task_id), seq=body.seq)
            else:
                await send({"type": "event.ack", **ack.model_dump(mode="json")})
        else:
            await send_error(ApiError(422, "protocol.unknown_frame", "未知的消息类型"))

    async def reader() -> None:
        async for text in websocket.iter_text():
            try:
                frame = json.loads(text)
            except ValueError:
                frame = None
            if not isinstance(frame, dict):
                await send_error(ApiError(422, "protocol.invalid_message", "消息必须是 JSON 对象"))
                continue
            if not await call(service.channel_valid, device_id, token_hash):
                # every inbound frame re-checks the grant: a member suspended after the handshake loses the channel at once
                await refuse()
                return
            try:
                await handle(frame)
            except ApiError as error:  # the service re-checks again when it delivers or records
                if error.status_code != 401:
                    raise
                await refuse()
                return

    async def pusher() -> None:
        while True:
            await asyncio.sleep(PUSH_POLL_SECONDS)
            if not await call(service.channel_valid, device_id, token_hash):  # revoked or the token was rotated
                await refuse()
                return
            await call(service.touch, device)
            if state["cursor"] is not None:
                try:
                    state["cursor"] = await push_from(state["cursor"])
                except ApiError as error:
                    if error.status_code != 401:
                        raise
                    await refuse()
                    return

    tasks = {asyncio.create_task(reader()), asyncio.create_task(pusher())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        return  # the peer or ASGI server ended the connection
    finally:
        # Drain both tasks before releasing their shared database session, even if the connection was cancelled.
        for task in tasks:
            task.cancel()
        with CancelScope(shield=True):
            await asyncio.gather(*tasks, return_exceptions=True)
    for task in done:
        error = None if task.cancelled() else task.exception()
        if error is not None and not isinstance(error, (WebSocketDisconnect, RuntimeError)):
            raise error
