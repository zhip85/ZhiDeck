from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from zhideck import ai_label
from zhideck.api.conventions import require_platform_admin
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.models import AuditEvent, User
from zhideck.models.ai_label import AiLabelSettings

router = APIRouter()


class AiLabelWrite(BaseModel):
    text_zh: str = Field(max_length=40)
    text_en: str = Field(max_length=80)
    position: str
    im_prefix: str = Field(max_length=80)
    row_version: int | None = None


class AiLabelResponse(BaseModel):
    text_zh: str
    text_en: str
    position: str
    im_prefix: str
    positions: list[str]
    row_version: int
    updated_by: str | None = None


def _response(db: Session) -> AiLabelResponse:
    row = db.get(AiLabelSettings, 1)
    current = ai_label.settings_of(db)
    return AiLabelResponse(
        text_zh=current.text_zh, text_en=current.text_en, position=current.position, im_prefix=current.im_prefix,
        positions=list(ai_label.POSITIONS), row_version=row.row_version if row else 0, updated_by=row.updated_by if row else None,
    )


@router.get("/platform/ai-label", response_model=AiLabelResponse, summary="AI 生成内容标识设置")
def get_ai_label(_: User = Depends(require_platform_admin), db: Session = Depends(get_db)) -> AiLabelResponse:
    return _response(db)


@router.put("/platform/ai-label", response_model=AiLabelResponse, summary="修改 AI 生成内容标识设置")
def put_ai_label(
    payload: AiLabelWrite,
    user: User = Depends(require_platform_admin),
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> AiLabelResponse:
    ai_label.save(
        db, text_zh=payload.text_zh, text_en=payload.text_en, position=payload.position, im_prefix=payload.im_prefix,
        updated_by=user.display_name, row_version=payload.row_version,
    )
    db.add(AuditEvent(tenant_id=None, actor_user_id=user.id, action="platform.ai_label_updated", details={"position": payload.position}))
    db.commit()
    return _response(db)
