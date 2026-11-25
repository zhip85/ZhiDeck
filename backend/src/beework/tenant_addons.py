"""Apply platform-approved add-ons to the actual subscription snapshot."""
from typing import Literal

from beework.models.plans import PlanVersion

AddonCode = Literal["extra_points", "custom_domain", "byok", "dynamic_team"]
ADDON_ENTITLEMENTS = {"custom_domain": ("custom_domain", True), "byok": ("byok", "model_keys"),
                      "dynamic_team": ("multi_agent", "all_long_tasks")}


def apply_addons(db, subscription, codes):
    version = db.get(PlanVersion, subscription.plan_version_id)
    selected = set(codes)
    quotas, entitlements = dict(subscription.quotas), dict(subscription.entitlements)
    points = version.quotas.get("monthly_points")
    quotas["monthly_points"] = points + (1_000_000 if "extra_points" in selected else 0) if points is not None else None
    for code, (key, value) in ADDON_ENTITLEMENTS.items():
        base = version.entitlements.get(key)
        entitlements[key] = (value if key == "multi_agent" else base or value) if code in selected else base
    subscription.quotas, subscription.entitlements = quotas, entitlements
    subscription.addons = {code: True for code in sorted(selected)}
