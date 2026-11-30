"""Separate platform and tenant administration of the portal builtin Agent."""
from fastapi import APIRouter, Depends
from pydantic import ValidationError
from sqlalchemy.orm import Session

from beework import portal_agent_settings
from beework.api.conventions import require_platform_admin
from beework.api.portal import _can
from beework.auth import require_csrf
from beework.db import get_db
from beework.errors import ApiError
from beework.models import Membership, User
from beework.rbac import require_tenant_permission
from beework.schemas.portal_agent import PortalAgentDraftWrite, PortalAgentPublish, PortalAgentTest

router = APIRouter()


def _state(db, member):
    from sqlalchemy import select

    from beework.models import PlatformModel
    result = portal_agent_settings.state(db, member.tenant_id if member else None)
    if member:
        from beework.api.assistants import _enabled_chat_models
        models, _ = _enabled_chat_models(db, member.tenant_id, "production")
        options = [model for model, _default in models]
    else:
        options = list(db.scalars(select(PlatformModel).where(PlatformModel.model_type == "chat")))
    result["model_options"] = [{"id": str(model.id), "name": model.display_name} for model in options]
    if member:
        from beework.models import Tenant
        from beework.tenant_access import tenant_access_mode
        tenant = db.get(Tenant, member.tenant_id)
        from beework.models.assistants import Assistant
        result["assistant_options"] = [{"id": str(a.id), "name": a.name} for a in db.scalars(select(Assistant).where(Assistant.tenant_id == member.tenant_id, Assistant.deleted_at.is_(None), Assistant.status == "published").order_by(Assistant.name))]
        result["can_edit"] = _can(db, member, "portal:edit") and tenant_access_mode(tenant.status, member.role) == "full"
    else:
        result["can_edit"] = True
    return result


def _change(db, tenant_id, actor_id, payload, publish=False):
    try:
        return portal_agent_settings.change(db, tenant_id, actor_id, payload.row_version,
            **({"publish": True, "platform_version_id": payload.platform_version_id,
                "rollback_version_id": payload.rollback_version_id} if publish else {"config": payload.config}))
    except ValidationError as exc:
        raise ApiError(422, "validation.invalid", "Agent 配置不合法，请检查字段") from exc


@router.get("/platform/portal-agent")
def platform_get(_user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    return _state(db, None)


@router.put("/platform/portal-agent")
def platform_save(payload: PortalAgentDraftWrite, user: User = Depends(require_platform_admin),
                  _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    _change(db, None, user.id, payload)
    return _state(db, None)


@router.post("/platform/portal-agent/publish")
def platform_publish(payload: PortalAgentPublish, user: User = Depends(require_platform_admin),
                     _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    _change(db, None, user.id, payload, True)
    return _state(db, None)


@router.get("/portal/agent")
def tenant_get(member: Membership = Depends(require_tenant_permission("portal:view")), db: Session = Depends(get_db)):
    return _state(db, member)


@router.put("/portal/agent")
def tenant_save(payload: PortalAgentDraftWrite, member: Membership = Depends(require_tenant_permission("portal:edit")),
                _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    _change(db, member.tenant_id, member.user_id, payload)
    return _state(db, member)


@router.post("/portal/agent/publish")
def tenant_publish(payload: PortalAgentPublish, member: Membership = Depends(require_tenant_permission("portal:edit")),
                   _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    _change(db, member.tenant_id, member.user_id, payload, True)
    return _state(db, member)


@router.post("/portal/agent/test")
def tenant_test(payload: PortalAgentTest, member: Membership = Depends(require_tenant_permission("portal:edit")),
                _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    from beework import portal_service
    from beework.channel_chat import start_chat, wait_for_reply
    from beework.models import AuditEvent
    from beework.portal_agent_config import compose_config
    from beework.portal_agent_runtime import target_for

    portal_service.require_portal_seat(member, db)
    platform = portal_agent_settings.live(db, None)
    try:
        config = compose_config(platform.config if platform else {}, payload.config)
    except ValidationError as exc:
        raise ApiError(422, "validation.invalid", "Agent 配置不合法") from exc
    target, _snapshot = target_for(db, member, None, payload.message, config_override=config)
    db.add(AuditEvent(tenant_id=member.tenant_id, actor_user_id=member.user_id,
                     action="portal_agent.tested", details={"fields": ", ".join(sorted(payload.config))}))
    run, _conversation = start_chat(db, target, source="test", channel_type="portal_test",
        channel_instance_id=None, external_id=str(member.user_id), end_user_name=None,
        message=payload.message, conversation_id=None,
        on_create=lambda conversation: setattr(conversation, "portal_agent_snapshot", _snapshot))
    reply = wait_for_reply(db.get_bind(), run.id, timeout_seconds=target.dsl.limits.timeout_seconds)
    return {"run_id": str(run.id), "content": reply["content"], "usage": reply["usage"]}


def _preview(db, tenant_id, payload):
    from sqlalchemy import select

    from beework.models import Tenant
    from beework.models.portal_agent import PortalAgentSettings, PortalAgentVersion
    from beework.portal_agent_config import compose_config
    from beework.schemas.portal_agent import PortalAgentConfig, PortalAgentOverrides

    schema = PortalAgentOverrides if tenant_id else PortalAgentConfig
    try:
        values = schema.model_validate(payload.config).model_dump(mode="json", exclude_unset=bool(tenant_id))
        platform = portal_agent_settings.live(db, None)
        effective = compose_config(platform.config if platform else {}, values) if tenant_id else values
    except ValidationError as exc:
        raise ApiError(422, "validation.invalid", "Agent 配置不合法") from exc
    published = portal_agent_settings.live(db, tenant_id)
    before = published.config if published else ({} if tenant_id else PortalAgentConfig().model_dump(mode="json"))
    changed = sorted(key for key in set(before) | set(values) if before.get(key) != values.get(key) or (key in before) != (key in values))
    affected = {}
    if tenant_id is None:
        tenant_ids = list(db.scalars(select(Tenant.id)))
        legacy = {row.tenant_id for row in db.scalars(select(PortalAgentSettings)) if row.legacy_mode and row.tenant_id}
        overrides = {row.scope: row.config for row in db.scalars(select(PortalAgentVersion).join(PortalAgentSettings,
            PortalAgentSettings.live_version_id == PortalAgentVersion.id).where(PortalAgentSettings.tenant_id.is_not(None)))}
        active = [overrides.get(str(tid), {}) for tid in tenant_ids
                  if overrides.get(str(tid), {}).get("mode", "legacy_assistant" if tid in legacy else "builtin") == "builtin"]
        affected = {key: sum(("model_id" if key == "model_policy" else key) not in config for config in active) for key in changed}
    previous_effective = portal_agent_settings.effective(db, tenant_id) if tenant_id else before
    if tenant_id:
        effective["legacy_assistant_id"] = portal_agent_settings.legacy_id(db, tenant_id, values)
    if tenant_id and effective["mode"] is None:
        effective["mode"] = previous_effective["mode"]
    errors = []
    try:
        portal_agent_settings.validate_publication(db, tenant_id, values)
    except ApiError as exc:
        errors.append({"code": exc.code, "message": exc.detail})
    model_ready, model_error = None, None
    if tenant_id and effective["mode"] == "builtin":
        from beework.portal_agent_runtime import model_for
        try:
            model_for(db, tenant_id, effective)
            model_ready = True
        except ApiError as exc:
            model_ready = False
            model_error = {"code": exc.code, "message": exc.detail}
    return {"effective": effective, "changed": changed, "affected": affected,
            "changes": [{"field": key, "before": previous_effective.get(key), "after": effective.get(key),
                         "before_source": "enterprise" if tenant_id and key in before else "platform",
                         "after_source": "enterprise" if tenant_id and key in values else "platform"} for key in changed],
            "can_publish": not errors, "validation_errors": errors, "model_ready": model_ready, "model_error": model_error}


@router.post("/platform/portal-agent/preview")
def platform_preview(payload: PortalAgentDraftWrite, _user: User = Depends(require_platform_admin),
                     _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    return _preview(db, None, payload)


@router.post("/portal/agent/preview")
def tenant_preview(payload: PortalAgentDraftWrite, member: Membership = Depends(require_tenant_permission("portal:edit")),
                   _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    return _preview(db, member.tenant_id, payload)
