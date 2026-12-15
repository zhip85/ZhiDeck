from sqlalchemy.orm import Session

from zhideck.config import settings
from zhideck.models.platform_settings import PlatformSettings
from zhideck.schemas.platform_settings import SidebarCards


def sidebar_cards_for(row: PlatformSettings | None) -> SidebarCards:
    stored = row.sidebar_cards if row is not None else {}
    return SidebarCards.model_validate({"help_center_url": settings.help_center_url, **stored})


def get_sidebar_cards(db: Session) -> SidebarCards:
    return sidebar_cards_for(db.get(PlatformSettings, 1))
