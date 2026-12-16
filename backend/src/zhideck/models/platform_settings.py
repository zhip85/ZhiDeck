from sqlalchemy import JSON, CheckConstraint, Integer
from sqlalchemy.orm import Mapped, mapped_column

from zhideck.models import Base
from zhideck.models.mixins import VersionedMixin


class PlatformSettings(Base, VersionedMixin):
    __tablename__ = "platform_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_platform_settings_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    sidebar_cards: Mapped[dict] = mapped_column(JSON, nullable=False)
