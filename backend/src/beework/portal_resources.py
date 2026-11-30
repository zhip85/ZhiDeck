"""Tenant-local published bindings; employee ACLs deliberately do not roll back.

No access row means the resource is visible to all employees; an explicit row can narrow or revoke that.
"""

import hashlib
import json
from uuid import UUID

from sqlalchemy import select

from beework import capability_registry as registry
from beework.api.common import lock_tenant
from beework.api.conventions import ensure_resource_in_scope
from beework.entitlements import ensure_entitlement
from beework.errors import ApiError
from beework.models import AuditEvent, Organization, User
from beework.models.assistants import Assistant, AssistantVersion
from beework.models.capabilities import Capability, PlatformSkill, Skill
from beework.models.capability_registry import CapabilityEntry
from beework.models.flow_connections import FlowConnection
from beework.models.knowledge import KnowledgeBase
from beework.models.portal import PortalApp
from beework.models.portal_resources import (
    PortalResourceAccess,
    PortalResourceSettings,
    PortalResourceVersion,
)
from beework.rbac import membership_can
from beework.schemas.portal_resources import ResourceDraft, ResourcePolicy

FEATURES = {
    "agent": "multi_agent",
    "skill": "skills",
    "mcp_tool": "mcp",
    "api_tool": "external_flows",
    "dify_workflow": "external_flows",
    "dify_chatflow": "external_flows",
}


def scope(tenant_id):
    return str(tenant_id) if tenant_id else "platform"


def live(db, tenant_id):
    row = db.get(PortalResourceSettings, scope(tenant_id), populate_existing=True)
    return (
        db.get(PortalResourceVersion, row.live_version_id, populate_existing=True)
        if row and row.live_version_id
        else None
    )


def policy(db):
    row = live(db, None)
    return ResourcePolicy.model_validate(row.config if row else {})


def source(db, entry):
    model = (
        KnowledgeBase
        if entry.kind == "kb"
        else Assistant
        if entry.kind == "agent"
        else FlowConnection
        if entry.kind.startswith("dify_")
        else Capability
    )
    row = db.get(model, entry.source_id, populate_existing=True)
    return row if row and row.tenant_id == entry.tenant_id else None


def token(db, entry):
    row = source(db, entry)
    if row is None:
        return "invalid"
    if entry.kind == "agent":
        return str(row.live_version_id) if row.live_version_id else "invalid"
    data = [
        str(entry.id),
        entry.row_version,
        entry.input_schema,
        entry.writes,
        getattr(row, "row_version", 0),
        str(getattr(row, "updated_at", "")),
    ]
    if entry.kind == "skill":
        skill = db.get(Skill, entry.source_id, populate_existing=True)
        if skill:
            data.extend([skill.package_version, skill.security_status, skill.platform_skill_id])
            builtin = (
                db.get(PlatformSkill, skill.platform_skill_id, populate_existing=True)
                if skill.platform_skill_id
                else None
            )
            if builtin:
                data.extend([builtin.updated_at, builtin.status, builtin.content])
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def entry_for_member(db, member, entry_id):
    entry = db.get(CapabilityEntry, entry_id)
    if entry is None or entry.tenant_id != member.tenant_id:
        raise ApiError(404, "not_found", "未找到资源")
    permission = (
        "knowledge:view"
        if entry.kind == "kb"
        else "portal:view"
        if entry.kind == "agent"
        else "capabilities:view"
    )
    if not membership_can(db, member, permission):
        raise ApiError(403, "permission.denied", "无权管理该类资源授权")
    row = source(db, entry)
    if row is not None:
        ensure_resource_in_scope(member, row, db)
    return entry


def available(db, tenant_id, entry, binding, *, frozen=False):
    source(db, entry)  # refresh status before resolving derived registry availability
    if registry.effective_status(db, tenant_id, [entry]).get(entry.id) != "available":
        return False
    if entry.kind == "agent":
        app = (
            db.get(PortalApp, UUID(str(binding["app_id"])), populate_existing=True)
            if binding.get("app_id")
            else None
        )
        if (
            app is None
            or app.tenant_id != tenant_id
            or app.source_type != "agent"
            or app.source_id != entry.source_id
            or app.status != "listed"
            or app.deleted_at
        ):
            return False
        try:
            version = db.get(AssistantVersion, UUID(str(binding["version"])))
        except ValueError:
            return False
        return bool(
            version
            and version.tenant_id == tenant_id
            and version.assistant_id == entry.source_id
            and (frozen or token(db, entry) == binding["version"])
        )
    return token(db, entry) == binding["version"]


def validate_bindings(db, member, config):
    p = policy(db)
    if config["bindings"] and not p.enabled:
        raise ApiError(403, "portal.resources_disabled", "平台已关闭门户资源调度")
    mounts, bases = set(), set()
    tools_per_source = {}
    for binding in config["bindings"]:
        entry = entry_for_member(db, member, UUID(binding["entry_id"]))
        if entry.kind not in p.allowed_kinds:
            raise ApiError(403, "portal.resource_kind_disabled", "平台不允许此类资源")
        if entry.kind in FEATURES:
            ensure_entitlement(db, member.tenant_id, FEATURES[entry.kind])
        if binding.get("app_id"):
            app = db.get(PortalApp, UUID(binding["app_id"]))
            if app is None or app.tenant_id != member.tenant_id:
                raise ApiError(404, "not_found", "未找到资源")
        if not available(db, member.tenant_id, entry, binding):
            raise ApiError(422, "portal.resource_invalid", "资源或发布版本已失效，请重新选择")
        (bases if entry.kind == "kb" else mounts).add(entry.source_id)
        if entry.kind != "kb":
            tools_per_source[entry.source_id] = tools_per_source.get(entry.source_id, 0) + 1
            if tools_per_source[entry.source_id] > 100:
                raise ApiError(422, "portal.resource_limit", "单个能力的工具数量超出运行时上限")
    if len(bases) > 20 or len(mounts) > 50:
        raise ApiError(422, "portal.resource_limit", "超出运行时的知识库或工具挂载上限")


def _lock(db, tenant_id):
    # Same platform-before-tenant lock order as T-183 publication/new conversation.
    db.scalar(
        select(User)
        .where(User.is_platform_admin.is_(True))
        .order_by(User.id)
        .limit(1)
        .with_for_update()
    )
    if tenant_id:
        lock_tenant(db, tenant_id)
    row = db.get(PortalResourceSettings, scope(tenant_id), populate_existing=True)
    if row is None:
        row = PortalResourceSettings(
            scope=scope(tenant_id), tenant_id=tenant_id, draft={}, row_version=0
        )
        db.add(row)
        db.flush()
    return row


def state(db, tenant_id):
    row, current = (
        db.get(PortalResourceSettings, scope(tenant_id), populate_existing=True),
        live(db, tenant_id),
    )
    versions = list(
        db.scalars(
            select(PortalResourceVersion)
            .where(PortalResourceVersion.scope == scope(tenant_id))
            .order_by(PortalResourceVersion.sequence.desc())
        )
    )
    default = {"bindings": []} if tenant_id else ResourcePolicy().model_dump()
    return {
        "row_version": row.row_version if row else 0,
        "draft": row.draft if row and row.draft else default,
        "effective": current.config if current else default,
        "live_version_id": str(current.id) if current else None,
        "versions": [{"id": str(v.id), "sequence": v.sequence} for v in versions],
        "policy": policy(db).model_dump(),
    }


def change(
    db, tenant_id, actor_id, expected, *, config=None, publish=False, rollback=None, member=None
):
    row = _lock(db, tenant_id)
    if expected != row.row_version:
        raise ApiError(409, "conflict.stale", "配置已修改，请刷新")
    values = config if config is not None else row.draft
    if rollback:
        old = db.get(PortalResourceVersion, rollback)
        if old is None or old.scope != row.scope:
            raise ApiError(404, "not_found", "未找到发布版本")
        values = old.config
    schema = ResourceDraft if tenant_id else ResourcePolicy
    values = schema.model_validate(values).model_dump(mode="json")
    if tenant_id:
        # Resolve tenant and visibility even for drafts. Invalidated old references may be removed.
        for binding in values["bindings"]:
            entry_for_member(db, member, UUID(binding["entry_id"]))
    if publish:
        if tenant_id:
            validate_bindings(db, member, values)
        previous = live(db, tenant_id)
        if tenant_id and previous:
            removed = {b["entry_id"] for b in previous.config["bindings"]} - {
                b["entry_id"] for b in values["bindings"]
            }
            for entry_id in removed:
                acl = db.get(PortalResourceAccess, (tenant_id, UUID(entry_id)))
                if acl:
                    acl.enabled, acl.row_version = False, acl.row_version + 1
        version = PortalResourceVersion(
            scope=row.scope,
            sequence=previous.sequence + 1 if previous else 1,
            config=values,
            actor_id=actor_id,
        )
        db.add(version)
        db.flush()
        row.live_version_id = version.id
    row.draft, row.row_version = values, row.row_version + 1
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            actor_user_id=actor_id,
            action="portal_resources.published" if publish else "portal_resources.draft_saved",
            details={
                "scope": row.scope,
                "version_id": str(row.live_version_id or ""),
                "rollback_version_id": str(rollback or ""),
                "row_version": str(row.row_version),
            },
        )
    )
    db.commit()
    return state(db, tenant_id)


def access_state(db, tenant_id, entry_id):
    row = db.get(PortalResourceAccess, (tenant_id, entry_id))
    return {
        "enabled": row.enabled if row else True,
        "audience": row.audience if row else "all",
        "organization_ids": row.organization_ids if row else [],
        "row_version": row.row_version if row else 0,
    }


def write_access(db, member, entry_id, payload):
    lock_tenant(db, member.tenant_id)
    entry_for_member(db, member, entry_id)
    if payload.enabled and payload.audience == "all" and member.role != "tenant_admin":
        raise ApiError(403, "permission.denied", "全公司资源授权需企业管理员")
    for org_id in payload.organization_ids:
        org = db.get(Organization, org_id)
        if org is None or org.tenant_id != member.tenant_id:
            raise ApiError(404, "not_found", "未找到组织")
        from beework.rbac import ensure_organization_scope

        ensure_organization_scope(member, org_id, db)
    row = db.get(PortalResourceAccess, (member.tenant_id, entry_id), populate_existing=True)
    if payload.row_version != (row.row_version if row else 0):
        raise ApiError(409, "conflict.stale", "访问范围已修改，请刷新")
    if row is None:
        row = PortalResourceAccess(tenant_id=member.tenant_id, entry_id=entry_id, row_version=0)
        db.add(row)
    row.enabled, row.audience = payload.enabled, payload.audience
    row.organization_ids = [str(i) for i in payload.organization_ids]
    row.row_version += 1
    db.add(
        AuditEvent(
            tenant_id=member.tenant_id,
            actor_user_id=member.user_id,
            action="portal_resources.access_changed",
            details={
                "entry_id": str(entry_id),
                "enabled": str(row.enabled),
                "audience": row.audience,
                "organization_ids": ",".join(row.organization_ids),
                "row_version": str(row.row_version),
            },
        )
    )
    db.commit()
    return access_state(db, member.tenant_id, entry_id)


def references(db, tenant_id, target_type, target_id):
    from beework.capability_catalog import TARGET_FOR_MOUNT, Referrer

    row = db.get(PortalResourceSettings, scope(tenant_id))
    current = live(db, tenant_id)
    layers = set()
    for layer, config in (
        ("draft", row.draft if row else {}),
        ("live", current.config if current else {}),
    ):
        for binding in config.get("bindings", []):
            entry = db.get(CapabilityEntry, UUID(binding["entry_id"]))
            if (
                entry
                and entry.tenant_id == tenant_id
                and entry.source_id == target_id
                and TARGET_FOR_MOUNT.get(registry.MOUNT_KEY[entry.kind]) == target_type
            ):
                layers.add(layer)
    return (
        [
            Referrer(
                "portal_resources",
                tenant_id,
                "门户内置企业 AI",
                "published" if "live" in layers else "draft",
                layers,
                {"mount"},
            )
        ]
        if layers
        else []
    )


from beework.capability_catalog import REFERENCE_PROVIDERS  # noqa: E402

REFERENCE_PROVIDERS.append(references)
