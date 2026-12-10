"""Read model for the employee's main conversation (T-197)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from zhideck import device_task_service, portal_service, workbench_policy
from zhideck.db import get_db
from zhideck.models import Membership
from zhideck.schemas.portal_main import (
    CapabilityCard,
    CloudCapabilityCard,
    LocalCapabilityCard,
    PortalCapabilityCards,
)

router = APIRouter(prefix="/portal/me")


def scenario_candidates(db: Session, membership: Membership) -> list[tuple[int, CapabilityCard]]:
    candidates: list[tuple[int, CapabilityCard]] = [
        (1 if app.featured else 2, CloudCapabilityCard(id=str(app.id), title=app.name, app_id=app.id))
        for app in portal_service.visible_apps(db, membership)
        if app.source_type == "agent" and app.mode == "chat"
    ]
    for device in device_task_service.list_devices(db, membership):
        policy, _, _ = workbench_policy.effective(db, membership.tenant_id, device.id, membership.user_id)
        if "file.read" in policy["allowed_actions"]:
            candidates.append((0, LocalCapabilityCard(id="workbench:file.read", action="file.read")))
            break
    return candidates


def recommend_cards(candidates: list[tuple[int, CapabilityCard]]) -> list[CapabilityCard]:
    # Deterministic interim rule. Production recommendation and same-score policy are pending product confirmation.
    return [card for _, card in sorted(candidates, key=lambda candidate: (candidate[0], candidate[1].id))]


@router.get("/capability-cards", response_model=PortalCapabilityCards)
def capability_cards(
    membership: Membership = Depends(portal_service.require_portal_seat), db: Session = Depends(get_db),
) -> PortalCapabilityCards:
    return PortalCapabilityCards(items=recommend_cards(scenario_candidates(db, membership)))
