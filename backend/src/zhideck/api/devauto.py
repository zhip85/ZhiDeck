from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import rbac
from zhideck.api.conventions import ApiError
from zhideck.auth import get_current_user, get_isolated_tenant_membership
from zhideck.config import settings
from zhideck.db import get_db
from zhideck.integrations import devauto
from zhideck.models import Membership, User
from zhideck.models.app_management import DEVAUTO_APP_KEY, AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.portal_service import require_portal_seat
from zhideck.schemas.devauto import DevAutoOverview

router = APIRouter()


def _authorized(db: Session, member: Membership, user: User) -> None:
    portal_employee = member.role == "employee" and member.custom_role_id is None
    if user.is_platform_admin or not (portal_employee or rbac.membership_can(db, member, "devauto:view")):
        raise ApiError(403, "auth.forbidden", "当前角色无权查看 DevAuto")
    # The instance covers the whole tenant.
    rbac.ensure_organization_scope(member, None, db)


def _active_mount(db: Session, member: Membership) -> AppMount | None:
    if member.tenant_id != settings.devauto_tenant_id or not settings.devauto_snapshot_url:
        return None
    return db.scalar(select(AppMount).join(RegisteredApp).where(
        AppMount.tenant_id == member.tenant_id, AppMount.enabled.is_(True),
        RegisteredApp.app_key == DEVAUTO_APP_KEY, RegisteredApp.status == "active",
    ))


def visible_mount(db: Session, member: Membership, user: User) -> AppMount | None:
    try:
        _authorized(db, member, user)
    except (ApiError, HTTPException):
        return None
    return _active_mount(db, member)


def _require_active_mount(
    member: Annotated[Membership, Depends(get_isolated_tenant_membership)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    _authorized(db, member, user)
    if _active_mount(db, member) is None:
        raise ApiError(404, "devauto.not_mounted", "当前企业未启用或绑定 DevAuto")


@router.get("/portal/me/devauto", response_model=DevAutoOverview, dependencies=[Depends(_require_active_mount)])
def overview(
    response: Response,
    member: Annotated[Membership, Depends(require_portal_seat)],
) -> DevAutoOverview:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return devauto.read_overview(member.tenant_id)
    except devauto.DevAutoUnavailable:
        raise ApiError(503, "devauto.unavailable", "暂时无法读取 DevAuto，请重试") from None
