"""Portal resource publication and independent employee-access administration."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import capability_registry
from zhideck import portal_resources as service
from zhideck.api.conventions import require_platform_admin
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.errors import ApiError
from zhideck.models import Membership, Organization, Tenant, User
from zhideck.models.capability_registry import CapabilityEntry
from zhideck.models.portal import PortalApp
from zhideck.rbac import ensure_organization_scope, membership_can, require_tenant_permission
from zhideck.schemas.portal_resources import (
    PolicyWrite,
    ResourceAccessWrite,
    ResourcePublish,
    ResourceWrite,
)
from zhideck.tenant_access import tenant_access_mode

router = APIRouter()
view = Depends(require_tenant_permission("portal:view"))
edit = Depends(require_tenant_permission("portal:edit"))
csrf = Depends(require_csrf)


def _state(db, member):
    result = service.state(db, member.tenant_id)
    result["can_edit"] = (
        membership_can(db, member, "portal:edit")
        and tenant_access_mode(db.get(Tenant, member.tenant_id).status, member.role) == "full"
    )
    capability_registry.ensure_backfilled(db, member.tenant_id)
    options = []
    entries = list(
        db.scalars(
            select(CapabilityEntry)
            .where(
                CapabilityEntry.tenant_id == member.tenant_id, CapabilityEntry.removed_at.is_(None)
            )
            .order_by(CapabilityEntry.kind, CapabilityEntry.name, CapabilityEntry.id)
        )
    )
    statuses = capability_registry.effective_status(db, member.tenant_id, entries)
    for entry in entries:
        try:
            service.entry_for_member(db, member, entry.id)
        except (ApiError, HTTPException):
            continue
        apps = (
            list(
                db.scalars(
                    select(PortalApp).where(
                        PortalApp.tenant_id == member.tenant_id,
                        PortalApp.source_id == entry.source_id,
                        PortalApp.source_type == "agent",
                        PortalApp.status == "listed",
                        PortalApp.deleted_at.is_(None),
                    )
                )
            )
            if entry.kind == "agent"
            else []
        )
        options.append(
            {
                "entry_id": str(entry.id),
                "name": entry.name,
                "kind": entry.kind,
                "version": service.token(db, entry),
                "status": statuses.get(entry.id, "invalid"),
                "apps": [{"id": str(a.id), "name": a.name} for a in apps],
                "access": service.access_state(db, member.tenant_id, entry.id),
            }
        )
    result["options"] = options
    result["organizations"] = []
    for org in db.scalars(
        select(Organization)
        .where(Organization.tenant_id == member.tenant_id)
        .order_by(Organization.name)
    ):
        try:
            ensure_organization_scope(member, org.id, db)
        except HTTPException:
            continue
        result["organizations"].append({"id": str(org.id), "name": org.name})
    return result


@router.get("/portal/agent/resources")
def get_resources(member: Membership = view, db: Session = Depends(get_db)):
    return _state(db, member)


@router.put("/portal/agent/resources")
def save_resources(
    payload: ResourceWrite, member: Membership = edit, _: None = csrf, db: Session = Depends(get_db)
):
    service.change(
        db,
        member.tenant_id,
        member.user_id,
        payload.row_version,
        config=payload.config.model_dump(mode="json"),
        member=member,
    )
    return _state(db, member)


@router.post("/portal/agent/resources/publish")
def publish_resources(
    payload: ResourcePublish,
    member: Membership = edit,
    _: None = csrf,
    db: Session = Depends(get_db),
):
    service.change(
        db,
        member.tenant_id,
        member.user_id,
        payload.row_version,
        publish=True,
        rollback=payload.rollback_version_id,
        member=member,
    )
    return _state(db, member)


@router.post("/portal/agent/resources/preview")
def preview_resources(
    payload: ResourceWrite, member: Membership = edit, _: None = csrf, db: Session = Depends(get_db)
):
    values = payload.config.model_dump(mode="json")
    for binding in values["bindings"]:
        service.entry_for_member(db, member, UUID(binding["entry_id"]))
    errors = []
    try:
        service.validate_bindings(db, member, values)
    except ApiError as exc:
        if exc.status_code == 404:
            raise
        errors.append({"code": exc.code, "message": exc.detail})
    before = service.state(db, member.tenant_id)["effective"]
    return {
        "before": before,
        "after": values,
        "can_publish": not errors,
        "errors": errors,
        "access_warning": "发布或回滚不会恢复员工已撤销的访问范围",
    }


@router.put("/portal/agent/resources/{entry_id}/access")
def set_access(
    entry_id: UUID,
    payload: ResourceAccessWrite,
    member: Membership = edit,
    _: None = csrf,
    db: Session = Depends(get_db),
):
    return service.write_access(db, member, entry_id, payload)


@router.get("/platform/portal-agent/resources")
def get_policy(_user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    return service.state(db, None)


@router.put("/platform/portal-agent/resources")
def save_policy(
    payload: PolicyWrite,
    user: User = Depends(require_platform_admin),
    _: None = csrf,
    db: Session = Depends(get_db),
):
    return service.change(
        db, None, user.id, payload.row_version, config=payload.config.model_dump(mode="json")
    )


@router.post("/platform/portal-agent/resources/publish")
def publish_policy(
    payload: ResourcePublish,
    user: User = Depends(require_platform_admin),
    _: None = csrf,
    db: Session = Depends(get_db),
):
    return service.change(
        db, None, user.id, payload.row_version, publish=True, rollback=payload.rollback_version_id
    )


@router.post("/platform/portal-agent/resources/preview")
def preview_policy(
    payload: PolicyWrite,
    _user: User = Depends(require_platform_admin),
    _: None = csrf,
    db: Session = Depends(get_db),
):
    return {
        "before": service.state(db, None)["effective"],
        "after": payload.config.model_dump(mode="json"),
        "can_publish": True,
        "errors": [],
    }
