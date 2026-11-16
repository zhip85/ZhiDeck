"""AI-generated content labelling for China-region tenants (T-131).

The platform administrator sets the wording and position once (``AiLabelSettings``); a tenant whose region is a China region gets the **explicit** label on
everything a channel delivers: a badge on website / H5 replies, ``ai_label`` next to ``ai_generated`` in Open API responses, and a text prefix for IM
channels. The **implicit** mark is the ``ai_generated`` / ``generator`` columns of the message record, written for every assistant reply. The exact wording
and placement the regulations require is confirmed with legal before launch; these are the configuration points, not a legal opinion.
"""
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from beework.errors import ApiError
from beework.models import Tenant, utc_now
from beework.models.ai_label import AiLabelSettings
from beework.regions import is_china_region

POSITIONS = ("bubble_footer", "bubble_corner")
DEFAULTS = {"text_zh": "AI 生成", "text_en": "AI-generated", "position": "bubble_footer", "im_prefix": "【AI 生成】"}


@dataclass(frozen=True)
class AiLabel:
    text_zh: str
    text_en: str
    position: str
    im_prefix: str

    def public(self) -> dict[str, str]:
        """What a page or an API caller needs to show it (the IM prefix is applied on the server)."""
        return {"zh": self.text_zh, "en": self.text_en, "position": self.position}


def settings_of(db: Session) -> AiLabel:
    row = db.get(AiLabelSettings, 1)
    if row is None:
        return AiLabel(**DEFAULTS)
    return AiLabel(row.text_zh, row.text_en, row.position, row.im_prefix)


def label_for_region(db: Session, region: str | None) -> AiLabel | None:
    """The label to show, or ``None`` where the region does not require one."""
    return settings_of(db) if is_china_region(region) else None


def label_for_tenant(db: Session, tenant_id: UUID) -> AiLabel | None:
    tenant = db.get(Tenant, tenant_id)
    return label_for_region(db, tenant.region if tenant else None)


def prefixed(text: str, label: AiLabel | None) -> str:
    """IM channels cannot show a badge: the label leads the text instead."""
    return text if label is None or not label.im_prefix else f"{label.im_prefix}{text}"


def validate(text_zh: str, text_en: str, position: str, im_prefix: str) -> tuple[str, str, str, str]:
    text_zh, text_en, im_prefix = text_zh.strip(), text_en.strip(), im_prefix.strip()
    if not text_zh or not text_en or not im_prefix:
        raise ApiError(422, "ai_label.empty", "标识文案和 IM 前缀都不能为空，否则 AI 生成内容将没有显式标识")
    if position not in POSITIONS:
        raise ApiError(422, "ai_label.position", "标识位置无效")
    return text_zh, text_en, position, im_prefix


def save(db: Session, *, text_zh: str, text_en: str, position: str, im_prefix: str, updated_by: str, row_version: int | None) -> AiLabelSettings:
    text_zh, text_en, position, im_prefix = validate(text_zh, text_en, position, im_prefix)
    row = db.get(AiLabelSettings, 1)
    if row is not None and row_version is not None and row.row_version != row_version:
        raise ApiError(409, "conflict", "设置已被他人修改，请刷新后重试")
    if row is None:
        row = AiLabelSettings(id=1, text_zh=text_zh, text_en=text_en, position=position, im_prefix=im_prefix, row_version=1)
        db.add(row)
    else:
        row.text_zh, row.text_en, row.position, row.im_prefix = text_zh, text_en, position, im_prefix
        row.row_version += 1
    row.updated_by, row.updated_at = updated_by, utc_now()
    return row
