from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from zhideck.api.conventions import check_row_version, require_platform_admin
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.models import AuditEvent, User
from zhideck.models.platform_settings import PlatformSettings
from zhideck.platform_settings import sidebar_cards_for
from zhideck.schemas.platform_settings import PlatformSettingsResponse, PlatformSettingsWrite

router = APIRouter()


def _settings_row(db: Session, *, lock: bool = False) -> PlatformSettings:
    row = db.get(PlatformSettings, 1, with_for_update=lock)
    if row is None:
        raise HTTPException(status_code=503, detail="平台设置未初始化")
    return row


@router.get("/platform/settings", response_model=PlatformSettingsResponse)
def get_platform_settings(
    _: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> PlatformSettingsResponse:
    row = _settings_row(db)
    return PlatformSettingsResponse(sidebar_cards=sidebar_cards_for(row), row_version=row.row_version)


@router.put("/platform/settings", response_model=PlatformSettingsResponse)
def put_platform_settings(
    payload: PlatformSettingsWrite,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PlatformSettingsResponse:
    row = _settings_row(db, lock=True)
    check_row_version(row, payload.row_version, db)
    before = sidebar_cards_for(row).model_dump()
    after = payload.sidebar_cards.model_dump()
    row.sidebar_cards = after
    row.row_version += 1
    row.updated_by = user.display_name[:64]
    db.add(AuditEvent(
        tenant_id=None,
        actor_user_id=user.id,
        action="platform.settings_updated",
        details={"fields": ",".join(key for key in after if before[key] != after[key])},
    ))
    response = PlatformSettingsResponse(sidebar_cards=payload.sidebar_cards, row_version=row.row_version)
    db.commit()
    return response
