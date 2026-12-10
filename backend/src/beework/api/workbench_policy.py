"""Workbench effective policy, offline grants and the policy change log (T-203/BC-01-B; PLAN 3.3).

Management tier L1 (the platform) sets the ceiling, tier L2 (the tenant admin) the enterprise policy, tier L3 (the employee) a
restriction on one of their own devices. Every write is checked against the tier above before it is stored, is audited, and
moves ``policy_version``. A device reads its own effective policy and offline grants with its channel token.

===================  ================================  =========================================================
tier                 who                               may
===================  ================================  =========================================================
management tier L1   platform administrator           set the ceiling of every tenant (``global``) or of one tenant
management tier L2   tenant admin                     set the enterprise policy inside the ceiling; withdraw an offline grant
management tier L3   the device's owner               narrow one of their own devices; never widen
device               channel token                    read its effective policy; list, verify and present offline grants
===================  ================================  =========================================================
"""

import json
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import device_task_service
from beework import workbench_policy as policy
from beework.api.common import lock_tenant
from beework.api.conventions import (
    ApiError,
    Page,
    Pagination,
    get_pagination,
    paginate,
    require_platform_admin,
)
from beework.api.device_channel import current_device
from beework.auth import get_isolated_tenant_membership, require_csrf, require_tenant_roles
from beework.db import get_db
from beework.models import AuditEvent, Membership, User
from beework.models.device_tasks import WorkbenchDevice
from beework.models.workbench_policy import PolicyCeiling, PolicyChangeEvent
from beework.schemas.workbench_policy import (
    EffectivePolicyResponse,
    OfflineGrantListResponse,
    OfflineGrantResponse,
    OfflineGrantRevokeRequest,
    OfflineGrantVerifyRequest,
    PolicyChangeEventResponse,
    PolicyDocument,
    PolicyRowResponse,
    PolicyWrite,
)

router = APIRouter()

def _require_version(existing: bool, sent: int | None, label: str) -> None:
    """Optimistic locking (RUL-005): once a policy row exists, a write must carry its current ``row_version``."""
    if existing and sent is None:
        raise ApiError(400, "validation.row_version_required", f"{label}已存在，请携带当前的 row_version")


def _own_device(db: Session, tenant_id: UUID, device_id: UUID, user_id: UUID) -> WorkbenchDevice:
    """The device the signed-in member is acting on. Another tenant's or another member's device is indistinguishable from a
    missing one (404, M2). A revoked device keeps its policy readable: its owner may still want to see why it may do nothing."""
    device = db.get(WorkbenchDevice, device_id)
    if device is None or device.tenant_id != tenant_id or device.user_id != user_id:
        raise ApiError(404, "not_found", "未找到指定资源")
    return device


def _effective(db: Session, tenant_id: UUID, device: WorkbenchDevice) -> EffectivePolicyResponse:
    document, version, tiers = policy.effective(db, tenant_id, device.id, device.user_id)
    revoked_reason = None
    if device.status != "active":
        revoked_reason = "device_revoked"
    elif db.scalar(
        select(Membership.id).where(Membership.tenant_id == tenant_id, Membership.user_id == device.user_id, Membership.status == "active")
    ) is None:
        revoked_reason = "member_not_active"
    if revoked_reason is not None:
        document = policy.deny_all()
    return EffectivePolicyResponse(
        tenant_id=tenant_id, user_id=device.user_id, device_id=device.id, policy_version=version, mgmt_tiers=tiers,
        policy=PolicyDocument(**document), revoked=revoked_reason is not None, revoked_reason=revoked_reason,
    )


def _dumps(document: dict) -> dict[str, str]:
    return {"document": json.dumps(policy.normalize(document), ensure_ascii=False, sort_keys=True)}


# -- management tier L1: the ceiling the platform sets ----------------------------------------------------


@router.get("/platform/workbench/policy-ceilings/{scope}", response_model=PolicyRowResponse)
def get_ceiling(scope: str, _: User = Depends(require_platform_admin), db: Session = Depends(get_db)) -> PolicyRowResponse:
    tenant_id = policy.check_scope(db, scope)
    scope = str(tenant_id) if tenant_id is not None else policy.GLOBAL
    row = db.get(PolicyCeiling, scope)
    if row is None:
        raise ApiError(404, "not_found", "该范围尚未设置策略上限")
    return PolicyRowResponse(mgmt_tier="L1", scope=scope, document=PolicyDocument(**row.document), row_version=row.row_version, updated_by=row.updated_by)


@router.put("/platform/workbench/policy-ceilings/{scope}", response_model=PolicyRowResponse)
def set_ceiling(
    scope: str,
    payload: PolicyWrite,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PolicyRowResponse:
    """Set a ceiling. Lowering the global ceiling narrows every tenant at once and closes what it newly forbids; the server stops
    dispatching under the old policy in the same transaction (P-01a)."""
    tenant_id = policy.check_scope(db, scope)
    scope = str(tenant_id) if tenant_id is not None else policy.GLOBAL
    # The global ceiling changes every tenant: take the tenant locks in a fixed order so two such writes cannot deadlock.
    affected = policy.locked_tenants(db, tenant_id)
    for each in affected:
        lock_tenant(db, each)
    row = db.get(PolicyCeiling, scope)
    _require_version(row is not None, payload.row_version, "该策略上限")
    row, version = policy.set_ceiling(
        db, scope=scope, document=payload.document.model_dump(), actor_user_id=user.id, actor_name=user.display_name,
        row_version=payload.row_version, affected=affected,
    )
    details = {"scope": scope, "mgmt_tier": "L1", "tenants_affected": str(len(affected)), **_dumps(row.document)}
    # A platform operation on tenants is audited twice: in the platform's trail and in each tenant's own.
    db.add(AuditEvent(tenant_id=None, actor_user_id=user.id, action="policy.ceiling_set", details=details))
    for each in affected:
        db.add(AuditEvent(tenant_id=each, actor_user_id=user.id, action="policy.ceiling_set", details=details))
    db.commit()
    return PolicyRowResponse(
        mgmt_tier="L1", scope=scope, document=PolicyDocument(**row.document), row_version=version, updated_by=row.updated_by,
    )


# -- management tier L2: the enterprise policy -----------------------------------------------------------


@router.get("/workbench/policy", response_model=PolicyRowResponse)
def get_enterprise(
    membership: Membership = Depends(require_tenant_roles("tenant_admin", hide_foreign_tenant=True)), db: Session = Depends(get_db),
) -> PolicyRowResponse:
    row = db.scalar(select(policy.PolicyEnterprise).where(policy.PolicyEnterprise.tenant_id == membership.tenant_id))
    return PolicyRowResponse(
        mgmt_tier="L2", scope=str(membership.tenant_id), document=PolicyDocument(**(row.document if row else policy.deny_all())),
        row_version=row.row_version if row else 0, updated_by=row.updated_by if row else None,
    )


@router.put("/workbench/policy", response_model=PolicyRowResponse)
def set_enterprise(
    payload: PolicyWrite,
    membership: Membership = Depends(require_tenant_roles("tenant_admin", hide_foreign_tenant=True)),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PolicyRowResponse:
    """Set the enterprise policy. Anything above the ceiling is refused with 409 ``policy.widens`` and audited (AC-BC01B-1).
    Taking something back re-checks the open tasks of every device against the new policy in this transaction (AC-BC01B-2)."""
    lock_tenant(db, membership.tenant_id)
    row = db.scalar(select(policy.PolicyEnterprise).where(policy.PolicyEnterprise.tenant_id == membership.tenant_id))
    _require_version(row is not None, payload.row_version, "企业授权策略")
    row, version, (closed, withdrawn) = policy.set_enterprise(
        db, tenant_id=membership.tenant_id, document=payload.document.model_dump(), actor_user_id=membership.user_id,
        actor_name=db.get(User, membership.user_id).display_name, row_version=payload.row_version,
    )
    db.add(AuditEvent(
        tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action="policy.enterprise_set",
        details={
            "mgmt_tier": "L2", "tasks_closed": str(closed), "offline_grants_withdrawn": str(withdrawn),
            "policy_version": str(policy.current_version(db, membership.tenant_id)), **_dumps(row.document),
        },
    ))
    db.commit()
    return PolicyRowResponse(
        mgmt_tier="L2", scope=str(membership.tenant_id), document=PolicyDocument(**row.document), row_version=version,
        updated_by=row.updated_by,
    )


@router.get("/workbench/policy/changes", response_model=Page[PolicyChangeEventResponse])
def list_changes(
    pagination: Pagination = Depends(get_pagination),
    membership: Membership = Depends(require_tenant_roles("tenant_admin", hide_foreign_tenant=True)),
    db: Session = Depends(get_db),
) -> Page[PolicyChangeEventResponse]:
    """Who moved ``policy_version``, when and why: the audit view of the policy for management tier L2."""
    statement = (
        select(PolicyChangeEvent).where(PolicyChangeEvent.tenant_id == membership.tenant_id)
        .order_by(PolicyChangeEvent.policy_version.desc(), PolicyChangeEvent.id)
    )
    items, total = paginate(db, statement, pagination)
    return Page[PolicyChangeEventResponse](
        items=[
            PolicyChangeEventResponse(
                id=e.id, policy_version=e.policy_version, mgmt_tier=e.mgmt_tier, device_id=e.device_id, user_id=e.user_id,
                reason=e.reason, document=PolicyDocument(**e.document), created_at=e.created_at,
            )
            for e in items
        ],
        total=total, limit=pagination.limit, offset=pagination.offset,
    )


# -- management tier L3: the employee's own restriction --------------------------------------------------


@router.get("/workbench/devices/{device_id}/policy", response_model=EffectivePolicyResponse)
def get_effective(
    device_id: UUID,
    membership: Membership = Depends(get_isolated_tenant_membership),
    db: Session = Depends(get_db),
) -> EffectivePolicyResponse:
    """The effective policy of one of the member's own devices: what the authorisation page shows (AC-WB01-5). Any active
    member may read their own, employees included."""
    lock_tenant(db, membership.tenant_id)
    return _effective(db, membership.tenant_id, _own_device(db, membership.tenant_id, device_id, membership.user_id))


@router.put("/workbench/devices/{device_id}/restriction", response_model=PolicyRowResponse)
def set_restriction(
    device_id: UUID,
    payload: PolicyWrite,
    membership: Membership = Depends(get_isolated_tenant_membership),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PolicyRowResponse:
    """Narrow one of the member's own devices. Anything wider than what the device may do now is refused with 409
    ``policy.widens`` and audited (AC-BC01B-1: management tier L3 can only narrow)."""
    lock_tenant(db, membership.tenant_id)
    _own_device(db, membership.tenant_id, device_id, membership.user_id)
    row = db.scalar(
        select(policy.PolicySelfRestriction).where(
            policy.PolicySelfRestriction.tenant_id == membership.tenant_id, policy.PolicySelfRestriction.device_id == device_id,
            policy.PolicySelfRestriction.user_id == membership.user_id,
        )
    )
    _require_version(row is not None, payload.row_version, "该设备的自管限制")
    row, version, (closed, withdrawn) = policy.set_self_restriction(
        db, tenant_id=membership.tenant_id, device_id=device_id, user_id=membership.user_id,
        document=payload.document.model_dump(), actor_name=db.get(User, membership.user_id).display_name, row_version=payload.row_version,
    )
    db.add(AuditEvent(
        tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action="policy.self_restricted",
        details={
            "mgmt_tier": "L3", "device_id": str(device_id), "tasks_closed": str(closed),
            "offline_grants_withdrawn": str(withdrawn), "policy_version": str(policy.current_version(db, membership.tenant_id)),
            **_dumps(row.document),
        },
    ))
    db.commit()
    return PolicyRowResponse(
        mgmt_tier="L3", scope=str(device_id), document=PolicyDocument(**row.document), row_version=version,
        updated_by=row.updated_by,
    )


# -- the device side: effective policy and offline grants, with the channel token --------------------------


@router.get("/device/policy", response_model=EffectivePolicyResponse)
def device_policy(device: WorkbenchDevice = Depends(current_device), db: Session = Depends(get_db)) -> EffectivePolicyResponse:
    """The device's own effective policy with its ``policy_version``. Revoked devices never get here: their token is refused
    with 401 first (M3: configuration pulled with an old token)."""
    lock_tenant(db, device.tenant_id)
    device_task_service.require_active_owner(db, device)
    return _effective(db, device.tenant_id, device)


@router.get("/device/offline-grants", response_model=OfflineGrantListResponse)
def device_grants(device: WorkbenchDevice = Depends(current_device), db: Session = Depends(get_db)) -> OfflineGrantListResponse:
    """Return current grants and revocations. Retrying a pull returns the same revocations."""
    lock_tenant(db, device.tenant_id)
    device_task_service.require_active_owner(db, device)
    return OfflineGrantListResponse(
        items=[OfflineGrantResponse.model_validate(grant) for grant in policy.live_grants(db, device)],
        server_public_key=policy.grant_public_key(db, device.tenant_id),
        revoked_grant_ids=policy.revoked_grants(db, device),
        effective_policy=_effective(db, device.tenant_id, device),
    )


@router.post("/device/offline-grants", response_model=OfflineGrantResponse, status_code=201)
def request_grant(
    device: WorkbenchDevice = Depends(current_device), db: Session = Depends(get_db),
) -> OfflineGrantResponse:
    """Ask for a signed offline grant. Refused (409) unless the effective policy allows offline execution."""
    lock_tenant(db, device.tenant_id)
    device_task_service.require_active_owner(db, device)
    grant = policy.issue_grant(db, tenant_id=device.tenant_id, device_id=device.id, user_id=device.user_id)
    db.commit()
    return OfflineGrantResponse.model_validate(grant)


@router.post("/device/offline-grants/verify", response_model=OfflineGrantResponse)
def verify_grant(
    payload: OfflineGrantVerifyRequest,
    device: WorkbenchDevice = Depends(current_device),
    db: Session = Depends(get_db),
) -> OfflineGrantResponse:
    """Have a snapshot checked online: signature, binding, withdrawal, expiry, policy_version and standing of the device (M8)."""
    lock_tenant(db, device.tenant_id)
    device_task_service.require_active_owner(db, device)
    grant = policy.verify_grant(
        db, tenant_id=device.tenant_id, device_id=device.id, user_id=device.user_id, payload=payload.payload,
        signature=payload.signature,
    )
    db.commit()
    return OfflineGrantResponse.model_validate(grant)


@router.post("/workbench/devices/{device_id}/offline-grants/revoke", response_model=OfflineGrantListResponse)
def revoke_grants(
    device_id: UUID,
    payload: OfflineGrantRevokeRequest,
    membership: Membership = Depends(require_tenant_roles("tenant_admin", hide_foreign_tenant=True)),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> OfflineGrantListResponse:
    """Withdraw every live offline grant of one device of the tenant (management tier L2)."""
    lock_tenant(db, membership.tenant_id)
    device = db.get(WorkbenchDevice, device_id)
    if device is None or device.tenant_id != membership.tenant_id:
        raise ApiError(404, "not_found", "未找到指定资源")
    withdrawn = policy.revoke_grants(db, device, reason=payload.reason, actor_user_id=membership.user_id)
    db.commit()
    return OfflineGrantListResponse(
        items=[], server_public_key=policy.grant_public_key(db, device.tenant_id), revoked_grant_ids=withdrawn,
    )
