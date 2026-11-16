from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from beework.models import Base, utc_now


class AiLabelSettings(Base):
    """The platform's AI-generated label for China-region tenants (T-131): wording, where it sits, and the text prefix for IM channels.
    A single row (id 1); no row means the defaults of ``ai_label.DEFAULTS``."""

    __tablename__ = "platform_ai_label_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    text_zh: Mapped[str] = mapped_column(String(40), nullable=False)
    text_en: Mapped[str] = mapped_column(String(80), nullable=False)
    position: Mapped[str] = mapped_column(String(24), nullable=False)
    im_prefix: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
