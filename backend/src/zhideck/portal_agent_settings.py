"""Published configuration resolution and concurrency-safe lifecycle."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck.errors import ApiError
from zhideck.models import AuditEvent
from zhideck.models.portal_agent import PortalAgentSettings, PortalAgentVersion
from zhideck.portal_agent_config import compose_config
from zhideck.schemas.portal_agent import PortalAgentConfig, PortalAgentOverrides


def scope_of(tenant_id: UUID | None) -> str:
    return str(tenant_id) if tenant_id else "platform"


def live(db: Session, tenant_id: UUID | None) -> PortalAgentVersion | None:
    row = db.get(PortalAgentSettings, scope_of(tenant_id))
    return db.get(PortalAgentVersion, row.live_version_id) if row and row.live_version_id else None


def effective(db: Session, tenant_id: UUID) -> dict:
    platform, tenant = live(db, None), live(db, tenant_id)
    result = compose_config(platform.config if platform else {}, tenant.config if tenant else {})
    if result["mode"] is None:
        row = db.get(PortalAgentSettings, scope_of(tenant_id))
        result["mode"] = "legacy_assistant" if row and row.legacy_mode else "builtin"
    result["legacy_assistant_id"] = legacy_id(db, tenant_id, tenant.config if tenant else {})
    return result


def legacy_id(db: Session, tenant_id: UUID, values: dict) -> str | None:
    if "legacy_assistant_id" in values:
        return values["legacy_assistant_id"]
    from zhideck.models.portal import PortalSettings
    old = db.get(PortalSettings, tenant_id)
    return str(old.default_assistant_id) if old and old.default_assistant_id else None


def state(db: Session, tenant_id: UUID | None) -> dict:
    scope = scope_of(tenant_id)
    row = db.get(PortalAgentSettings, scope)
    platform = live(db, None)
    version = live(db, tenant_id)
    versions = list(db.scalars(select(PortalAgentVersion).where(PortalAgentVersion.scope == scope).order_by(PortalAgentVersion.sequence.desc())))
    return {
        "row_version": row.row_version if row else 0,
        "draft": row.draft if row else {},
        "live_version_id": str(version.id) if version else None,
        "platform_version_id": str(platform.id) if platform else None,
        "platform_version": platform.sequence if platform else 0,
        "platform_defaults": PortalAgentConfig.model_validate(platform.config if platform else {}).model_dump(mode="json"),
        "effective": effective(db, tenant_id) if tenant_id else PortalAgentConfig.model_validate(platform.config if platform else {}).model_dump(mode="json"),
        "versions": [{"id": str(v.id), "sequence": v.sequence, "created_at": v.created_at.isoformat()} for v in versions],
    }


def _lock(db: Session, tenant_id: UUID | None) -> PortalAgentSettings:
    # Serializes initial creation as well as later writes; reads never create settings.
    from zhideck.api.common import lock_tenant
    from zhideck.models import User

    if tenant_id:
        lock_tenant(db, tenant_id)
    else:
        # Platform admin identities are durable and predate this singleton.
        db.scalar(select(User).where(User.is_platform_admin.is_(True)).order_by(User.id).limit(1).with_for_update())
    scope = scope_of(tenant_id)
    row = db.get(PortalAgentSettings, scope, populate_existing=True)
    if row is None:
        row = PortalAgentSettings(scope=scope, tenant_id=tenant_id, draft={}, row_version=0, legacy_mode=False)
        db.add(row)
        db.flush()
    return row


def change(db: Session, tenant_id: UUID | None, actor_id: UUID, expected: int, *, config: dict | None = None,
           publish: bool = False, platform_version_id: UUID | None = None, rollback_version_id: UUID | None = None) -> dict:
    # Lock the platform first for all publication paths, then the tenant: one lock order.
    if tenant_id and publish:
        _lock(db, None)
    row = _lock(db, tenant_id)
    if row.row_version != expected:
        raise ApiError(409, "conflict.stale", "配置已修改，请刷新后重试")
    if publish:
        platform = live(db, None)
        if tenant_id and (platform.id if platform else None) != platform_version_id:
            raise ApiError(409, "conflict.stale", "平台配置已发布新版本，请重新预览")
        source = db.get(PortalAgentVersion, rollback_version_id) if rollback_version_id else None
        if rollback_version_id and (source is None or source.scope != row.scope):
            raise ApiError(404, "not_found", "未找到指定版本")
        values = source.config if source else row.draft
    else:
        values = config or {}
    schema = PortalAgentOverrides if tenant_id else PortalAgentConfig
    values = schema.model_validate(values).model_dump(mode="json", exclude_unset=bool(tenant_id))
    if tenant_id:
        if "legacy_assistant_id" in values and values["legacy_assistant_id"]:
            validate_legacy_reference(db, tenant_id, values["legacy_assistant_id"])
        if publish:
            values["legacy_assistant_id"] = legacy_id(db, tenant_id, values)
        compose_config(live(db, None).config if live(db, None) else {}, values)
    if publish:
        validate_publication(db, tenant_id, values)
    before = row.draft if not publish else (live(db, tenant_id).config if live(db, tenant_id) else {})
    changed = sorted(key for key in set(before) | set(values) if before.get(key) != values.get(key) or (key in before) != (key in values))
    row.draft = values
    if publish:
        previous = live(db, tenant_id)
        version = PortalAgentVersion(scope=row.scope, sequence=previous.sequence + 1 if previous else 1, config=values, actor_id=actor_id)
        db.add(version)
        db.flush()
        row.live_version_id = version.id
    row.row_version += 1
    db.add(AuditEvent(tenant_id=tenant_id, actor_user_id=actor_id,
                      action="portal_agent.published" if publish else "portal_agent.draft_saved",
                      details={"scope": row.scope, "fields": ", ".join(changed), "row_version": str(row.row_version),
                               "version_id": str(row.live_version_id) if row.live_version_id else "",
                               "mode": effective(db, tenant_id)["mode"] if tenant_id else "platform",
                               "rollback_version_id": str(rollback_version_id) if rollback_version_id else ""}))
    db.commit()
    return state(db, tenant_id)


def validate_publication(db: Session, tenant_id: UUID | None, values: dict) -> None:
    """Shared read-only checks: preview and publication must use identical rules."""
    if not tenant_id and values.get("model_id"):
        from zhideck.models import PlatformModel
        model = db.get(PlatformModel, UUID(values["model_id"]))
        if model is None or model.model_type != "chat" or model.status != "healthy":
            raise ApiError(422, "portal.default_model_invalid", "请选择可用的对话模型")
    if tenant_id:
        if values.get("legacy_assistant_id"):
            validate_legacy_reference(db, tenant_id, values["legacy_assistant_id"])
        combined = compose_config(live(db, None).config if live(db, None) else {}, values)
        if combined["mode"] is None:
            combined["mode"] = effective(db, tenant_id)["mode"]
        if combined["model_explicit"] and combined["model_id"]:
            from zhideck.portal_agent_runtime import model_for
            model_for(db, tenant_id, combined)
        if combined["mode"] == "legacy_assistant":
            validate_legacy_reference(db, tenant_id, legacy_id(db, tenant_id, values))


def validate_legacy_reference(db: Session, tenant_id: UUID, assistant_id: str | None) -> None:
    from zhideck.models.assistants import Assistant

    if assistant_id:
        assistant = db.get(Assistant, UUID(assistant_id))
        if assistant is None or assistant.tenant_id != tenant_id or assistant.deleted_at is not None:
            raise ApiError(404, "not_found", "未找到指定智能体")
        if assistant.status == "published":
            return
    raise ApiError(422, "portal.default_agent_invalid", "请选择本企业已发布的兼容智能体")
