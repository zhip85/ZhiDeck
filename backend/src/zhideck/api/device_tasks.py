"""Cross-device tasks from the employee's side: the portal and Workbench submit and look back (T-188/SV-01).

Everything here is the caller's own: another employee's task is indistinguishable from a missing one (404), another
employee's device is refused (403) and another tenant's device or task is a 404.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import device_task_service as service
from zhideck.api.conventions import ApiError, Page, Pagination, get_pagination, paginate
from zhideck.auth import get_tenant_membership, require_csrf
from zhideck.db import get_db
from zhideck.models import Membership
from zhideck.models.device_tasks import DeviceTask
from zhideck.schemas.device_tasks import (
    DeviceList,
    StateMachineResponse,
    TaskDetail,
    TaskEntry,
    TaskSubmitRequest,
)

router = APIRouter(prefix="/device-tasks", tags=["device-tasks"])


@router.get("/state-machine", response_model=StateMachineResponse)
def get_state_machine(_: Membership = Depends(get_tenant_membership)):
    return service.state_machine()


@router.get("/devices", response_model=DeviceList)
def list_my_devices(membership: Membership = Depends(get_tenant_membership), db: Session = Depends(get_db)):
    return DeviceList(items=service.list_devices(db, membership))


@router.get("", response_model=Page[TaskEntry])
def list_my_tasks(
    status: str | None = Query(default=None),
    device_id: UUID | None = Query(default=None),
    pagination: Pagination = Depends(get_pagination),
    membership: Membership = Depends(get_tenant_membership),
    db: Session = Depends(get_db),
):
    if status is not None and status not in service.STATES:
        raise ApiError(422, "validation.invalid", "status：不是有效的任务状态")
    statement = select(DeviceTask).where(DeviceTask.tenant_id == membership.tenant_id, DeviceTask.user_id == membership.user_id)
    if status is not None:
        statement = statement.where(DeviceTask.status == status)
    if device_id is not None:
        statement = statement.where(DeviceTask.device_id == device_id)
    items, total = paginate(db, statement.order_by(DeviceTask.created_at.desc(), DeviceTask.id), pagination)
    return Page[TaskEntry](
        items=[service.to_entry(task) for task in items], total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.post("", response_model=TaskEntry, status_code=201)
def submit_task(
    payload: TaskSubmitRequest,
    response: Response,
    membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    task, created = service.submit_task(db, membership, payload)
    if not created:
        response.status_code = 200  # the same idempotency key: the task that already exists
    return service.to_entry(task)


@router.get("/{task_id}", response_model=TaskDetail)
def get_task(task_id: UUID, membership: Membership = Depends(get_tenant_membership), db: Session = Depends(get_db)):
    return service.to_detail(db, service.get_own_task(db, membership, task_id))


@router.post("/{task_id}/cancel", response_model=TaskEntry)
def cancel_task(
    task_id: UUID,
    membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    return service.to_entry(service.cancel_task(db, membership, task_id))
