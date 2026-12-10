"""Tenant-owned builtin identity and frozen portal conversation targets."""
import hashlib
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import portal_agent_settings as settings
from zhideck.errors import ApiError
from zhideck.models import Membership, Organization, Tenant
from zhideck.models.assistants import Assistant, AssistantVersion
from zhideck.models.conversations import Conversation


def model_for(db: Session, tenant_id: UUID, config: dict) -> UUID:
    from zhideck.api.assistants import _enabled_chat_models
    models, _ = _enabled_chat_models(db, tenant_id, "production")
    usable = {str(m.id): m for m, _default in models if m.status not in ("disabled", "unavailable")}
    preferred = config.get("model_id")
    if preferred and preferred in usable:
        return usable[preferred].id
    if not config.get("model_explicit") or preferred is None:
        for model, default in models:
            if default and str(model.id) in usable:
                return model.id
    raise ApiError(503, "portal.agent_not_ready", "企业 AI 尚未配置可用模型，请联系企业管理员")


def target_for(db: Session, member: Membership, existing: Conversation | None, message: str, *, config_override: dict | None = None):
    from zhideck.channel_chat import resolve_target
    from zhideck.integrations.litellm import model_alias
    from zhideck.runtime.dsl import AssistantDSLv1

    tenant = db.get(Tenant, member.tenant_id)
    frozen = existing.portal_agent_snapshot if existing else None
    if frozen:
        model_for(db, tenant.id, {**frozen["effective"], "model_explicit": True, "model_id": frozen["model_id"]})
        return resolve_target(db, tenant, existing.assistant_id, "production", message,
                              frozen_version_id=UUID(frozen["assistant_version_id"])), frozen
    # Resolve values and publication identifiers under the same lock order as publication.
    # Otherwise a platform publish between the two reads can label an old snapshot with a new version.
    settings._lock(db, None)
    row = settings._lock(db, tenant.id)
    config = config_override if config_override is not None else settings.effective(db, tenant.id)
    model_id = model_for(db, tenant.id, config)
    assistant = db.get(Assistant, row.assistant_id) if row.assistant_id else None
    if assistant is None:
        root_id = db.scalar(select(Organization.id).where(Organization.tenant_id == tenant.id, Organization.parent_id.is_(None)))
        if root_id is None:
            raise ApiError(409, "portal.agent_not_ready", "企业组织尚未初始化")
        assistant = Assistant(tenant_id=tenant.id, organization_id=root_id, name="企业 AI", status="builtin",
                              visibility="own_org", draft_config={})
        db.add(assistant)
        db.flush()
        row.assistant_id = assistant.id
        from zhideck.models import AuditEvent
        db.add(AuditEvent(tenant_id=tenant.id, actor_user_id=member.user_id,
                         action="portal_agent.initialized", details={"assistant_id": str(assistant.id)}))
    from zhideck.portal_resource_runtime import freeze, mount_snapshot
    resources = freeze(db, tenant.id)
    platform, enterprise = settings.live(db, None), settings.live(db, tenant.id)
    fingerprint = hashlib.sha256(json.dumps([config, resources, str(model_id), str(platform.id) if platform else None,
        str(enterprise.id) if enterprise else None], sort_keys=True).encode()).hexdigest()
    version = db.get(AssistantVersion, assistant.live_version_id) if assistant.live_version_id else None
    if version is None or version.snapshot.get("portal_fingerprint") != fingerprint:
        dsl = AssistantDSLv1(prompt="\n\n".join(x for x in [config["base_prompt"], config["additional_prompt"]] if x),
                             model_alias=model_alias(model_id), answer_style=config["answer_style"], greeting=config["welcome"])
        dsl = mount_snapshot(db, tenant.id, resources, dsl)
        version = AssistantVersion(tenant_id=tenant.id, assistant_id=assistant.id,
            version_seq=version.version_seq + 1 if version else 1, version=fingerprint[:16],
            snapshot={"dsl": dsl.model_dump(mode="json"), "model_id": str(model_id), "config": {}, "portal_fingerprint": fingerprint})
        db.add(version)
        db.flush()
        assistant.live_version_id = version.id
    snapshot = {"kind": "builtin", "resources": resources, "effective": config, "model_id": str(model_id), "assistant_version_id": str(version.id),
                "platform_version_id": str(platform.id) if platform else None,
                "tenant_version_id": str(enterprise.id) if enterprise else None}
    return resolve_target(db, tenant, assistant.id, "production", message, frozen_version_id=version.id), snapshot
