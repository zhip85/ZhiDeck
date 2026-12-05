"""Workbench device licence, certificate issuing / revoking and handshake (T-203/BC-01-A)."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import device_service as devices
from beework import device_task_service
from beework.api.common import lock_tenant
from beework.api.conventions import (
    ApiError,
    Page,
    Pagination,
    check_row_version,
    ensure_resource_in_scope,
    get_pagination,
    normalize_name,
    paginate,
    require_platform_admin,
)
from beework.auth import get_tenant_membership, require_csrf
from beework.cross_end_service import revoke_confirmations
from beework.db import get_db
from beework.models import AuditEvent, Membership, Tenant, User
from beework.models.device_tasks import WorkbenchDevice
from beework.models.devices import DeviceCertificate, DeviceLicense
from beework.rbac import require_tenant_permission
from beework.schemas.devices import (
    DeviceHandshakeResponse,
    DeviceIssueRequest,
    DeviceIssueResponse,
    DeviceLicenseResponse,
    DeviceLicenseUpdate,
    DeviceResponse,
    DeviceRevokeRequest,
)

router = APIRouter()


def _license_response(db: Session, tenant_id: UUID) -> DeviceLicenseResponse:
    row = db.scalar(select(DeviceLicense).where(DeviceLicense.tenant_id == tenant_id))
    limit = row.device_limit if row is not None else 0
    active = devices.active_count(db, tenant_id)
    return DeviceLicenseResponse(
        device_limit=limit, active=active, remaining=max(limit - active, 0),
        row_version=row.row_version if row is not None else 0,
    )


# -- tenant side (management tier L2) ---------------------------------------------------------------


@router.get('/devices/license', response_model=DeviceLicenseResponse)
def get_device_license(
    membership: Membership = Depends(require_tenant_permission('devices:view')), db: Session = Depends(get_db),
) -> DeviceLicenseResponse:
    return _license_response(db, membership.tenant_id)


@router.get('/devices', response_model=Page[DeviceResponse])
def list_devices(
    status: str | None = Query(default=None, pattern='^(active|revoked)$'),
    user_id: UUID | None = None,
    pagination: Pagination = Depends(get_pagination),
    membership: Membership = Depends(require_tenant_permission('devices:view')),
    db: Session = Depends(get_db),
) -> Page[DeviceResponse]:
    statement = select(DeviceCertificate).where(DeviceCertificate.tenant_id == membership.tenant_id)
    if status:
        statement = statement.where(DeviceCertificate.status == status)
    if user_id:
        statement = statement.where(DeviceCertificate.user_id == user_id)
    statement = statement.order_by(DeviceCertificate.created_at.desc(), DeviceCertificate.id)
    items, total = paginate(db, statement, pagination)
    return Page[DeviceResponse](items=items, total=total, limit=pagination.limit, offset=pagination.offset)


@router.post('/devices', status_code=201, response_model=DeviceIssueResponse)
def issue_device(
    payload: DeviceIssueRequest,
    membership: Membership = Depends(require_tenant_permission('devices:manage')),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> DeviceIssueResponse:
    lock_tenant(db, membership.tenant_id)  # serialises the quota check against concurrent issuing
    name = normalize_name(payload.name, 80)
    target = db.scalar(
        select(Membership).where(
            Membership.tenant_id == membership.tenant_id, Membership.user_id == payload.user_id,
            Membership.status == 'active',
        )
    )
    if target is None:
        raise ApiError(404, 'not_found', '未找到指定成员')
    device, certificate_pem, ca_pem = devices.issue(
        db, membership.tenant_id, name=name, user_id=payload.user_id, csr_pem=payload.csr_pem,
        validity_days=payload.validity_days, actor_id=membership.user_id,
    )
    db.add(AuditEvent(
        tenant_id=membership.tenant_id, actor_user_id=membership.user_id, target_user_id=payload.user_id,
        action='device.issued',
        details={
            'device_id': str(device.id), 'device_name': name, 'serial': device.serial,
            'fingerprint': device.fingerprint, 'not_after': device.not_after.isoformat(),
        },
    ))
    db.commit()
    return DeviceIssueResponse(
        **DeviceResponse.model_validate(device).model_dump(), certificate_pem=certificate_pem, ca_certificate_pem=ca_pem,
    )


@router.get('/devices/{device_id}', response_model=DeviceResponse)
def get_device(
    device_id: UUID,
    membership: Membership = Depends(require_tenant_permission('devices:view')),
    db: Session = Depends(get_db),
) -> DeviceCertificate:
    device = db.get(DeviceCertificate, device_id)
    if device is None:
        raise ApiError(404, 'not_found', '未找到指定资源')
    ensure_resource_in_scope(membership, device, db)  # another tenant's device -> 404
    return device


@router.post('/devices/{device_id}/revoke', response_model=DeviceResponse)
def revoke_device(
    device_id: UUID,
    payload: DeviceRevokeRequest,
    membership: Membership = Depends(require_tenant_permission('devices:manage')),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> DeviceCertificate:
    lock_tenant(db, membership.tenant_id)
    device = db.get(DeviceCertificate, device_id)
    if device is None:
        raise ApiError(404, 'not_found', '未找到指定资源')
    ensure_resource_in_scope(membership, device, db)
    if device.status == 'revoked':
        raise ApiError(409, 'device.already_revoked', '该设备已被吊销')
    now = datetime.now(UTC)
    device.status, device.revoked_at, device.revoked_by = 'revoked', now, membership.user_id
    device.revoke_reason = (payload.reason or '').strip() or None
    # The same transaction cuts the device off the task channel (055 A02): token gone, waiting tasks cancelled, started ones sent to
    # review, pending and approved confirmations of the device revoked. Nothing is left that the old certificate or token can use.
    channel = db.get(WorkbenchDevice, device.id)
    tasks_closed = 0
    if channel is not None and channel.tenant_id == device.tenant_id:
        tasks_closed = device_task_service.revoke_device(db, channel, membership.user_id, now)
    confirmations_revoked = revoke_confirmations(
        db, tenant_id=device.tenant_id, reason='device_revoked', actor_user_id=membership.user_id, device_id=device.id,
    )
    db.add(AuditEvent(
        tenant_id=membership.tenant_id, actor_user_id=membership.user_id, target_user_id=device.user_id,
        action='device.revoked',
        details={
            'device_id': str(device.id), 'device_name': device.name, 'revoked_at': now.isoformat(),
            'tasks_closed': str(tasks_closed), 'confirmations_revoked': str(confirmations_revoked),
            **({'reason': device.revoke_reason} if device.revoke_reason else {}),
        },
    ))
    db.commit()
    return device


@router.post('/devices/handshake', response_model=DeviceHandshakeResponse)
def device_handshake(
    membership: Membership = Depends(get_tenant_membership),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
    x_device_proxy_token: str | None = Header(default=None),
    x_device_cert: str | None = Header(default=None),
) -> DeviceHandshakeResponse:
    """The device identity is the client certificate of the mutual-TLS connection (forwarded by the trusted proxy), never a body."""
    cert = devices.client_certificate(db, membership.tenant_id, membership.user_id, x_device_proxy_token, x_device_cert)
    device, token = devices.handshake(db, membership.tenant_id, membership.user_id, cert)
    return DeviceHandshakeResponse(
        device_id=device.id, tenant_id=device.tenant_id, user_id=device.user_id, name=device.name,
        not_after=device.not_after, channel_token=token,
    )


# -- platform side (management tier L1) -------------------------------------------------------------


@router.get('/platform/tenants/{tenant_id}/device-license', response_model=DeviceLicenseResponse)
def platform_get_device_license(
    tenant_id: UUID, _: User = Depends(require_platform_admin), db: Session = Depends(get_db),
) -> DeviceLicenseResponse:
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, 'not_found', '未找到指定企业')
    return _license_response(db, tenant_id)


@router.put('/platform/tenants/{tenant_id}/device-license', response_model=DeviceLicenseResponse)
def platform_set_device_license(
    tenant_id: UUID,
    payload: DeviceLicenseUpdate,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> DeviceLicenseResponse:
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, 'not_found', '未找到指定企业')
    lock_tenant(db, tenant_id)
    row = db.scalar(select(DeviceLicense).where(DeviceLicense.tenant_id == tenant_id))
    previous = row.device_limit if row is not None else 0
    if row is None:
        db.add(DeviceLicense(
            tenant_id=tenant_id, device_limit=payload.device_limit, row_version=1, updated_by=user.display_name[:64],
        ))
    else:
        if payload.row_version is not None:
            check_row_version(row, payload.row_version, db)
        row.device_limit = payload.device_limit
        row.row_version += 1
        row.updated_by = user.display_name[:64]
    details = {
        'target_tenant_id': str(tenant_id), 'previous_limit': str(previous), 'device_limit': str(payload.device_limit),
    }
    # A platform operation on a tenant is audited twice: in the tenant's own trail and in the platform's.
    db.add(AuditEvent(tenant_id=tenant_id, actor_user_id=user.id, action='device_license.updated', details=details))
    db.add(AuditEvent(tenant_id=None, actor_user_id=user.id, action='device_license.updated', details=details))
    db.commit()
    return _license_response(db, tenant_id)
