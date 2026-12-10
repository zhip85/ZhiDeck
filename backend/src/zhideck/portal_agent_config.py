"""Pure two-level configuration composition, independent of persistence and credentials."""
from zhideck.schemas.portal_agent import PortalAgentConfig, PortalAgentOverrides


def compose_config(platform: dict, overrides: dict) -> dict:
    effective = PortalAgentConfig.model_validate(platform).model_dump(mode="json")
    custom = PortalAgentOverrides.model_validate(overrides).model_dump(mode="json", exclude_unset=True)
    mode = custom.pop("mode", None)
    legacy_assistant_id = custom.pop("legacy_assistant_id", None)
    additional_prompt = custom.pop("additional_prompt", "")
    explicit_model = "model_id" in custom
    model_id = custom.pop("model_id", None)
    effective.update(custom)
    # None is an explicit request for the tenant default, not a platform fallback.
    if explicit_model:
        effective.update(model_policy="prefer_model" if model_id else "tenant_default", model_id=model_id)
    validated = PortalAgentConfig.model_validate(effective).model_dump(mode="json")
    validated["additional_prompt"] = additional_prompt
    validated["mode"] = mode
    validated["legacy_assistant_id"] = legacy_assistant_id
    validated["model_explicit"] = explicit_model
    return validated
