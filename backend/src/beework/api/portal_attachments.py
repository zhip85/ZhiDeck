from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import file_store, portal_attachments, portal_service
from beework.auth import require_csrf
from beework.db import get_db
from beework.errors import ApiError
from beework.models import AuditEvent, Membership
from beework.models.portal_attachments import PortalAttachment
from beework.schemas.portal_attachments import PortalAttachmentEntry

router = APIRouter()
seat = Depends(portal_service.require_portal_seat)


def _feature(db: Session, membership: Membership) -> None:
    if not portal_service.feature_enabled(db, membership.tenant_id, "file_upload"):
        raise ApiError(403, "portal.feature_disabled", "管理员已关闭文件上传")


def _entry(attachment: PortalAttachment) -> PortalAttachmentEntry:
    return PortalAttachmentEntry(
        id=attachment.id, filename=attachment.filename, format=attachment.format, size_bytes=attachment.size_bytes,
    )


@router.post("/portal/me/attachments", response_model=PortalAttachmentEntry, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    request: Request,
    filename: str = Query(min_length=1, max_length=300),
    membership: Membership = seat,
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PortalAttachmentEntry:
    _feature(db, membership)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > portal_attachments.MAX_FILE_BYTES:
        raise ApiError(413, "portal.attachment_too_large", "单个附件不能超过 10 MB")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > portal_attachments.MAX_FILE_BYTES:
            raise ApiError(413, "portal.attachment_too_large", "单个附件不能超过 10 MB")
        chunks.append(chunk)
    attachment = await run_in_threadpool(
        portal_attachments.store_upload, db, membership, filename, b"".join(chunks),
    )
    return _entry(attachment)


@router.delete("/portal/me/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(
    attachment_id: UUID,
    membership: Membership = seat,
    _: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> Response:
    attachment = db.scalar(select(PortalAttachment).where(
        PortalAttachment.id == attachment_id,
        PortalAttachment.tenant_id == membership.tenant_id,
        PortalAttachment.owner_user_id == membership.user_id,
    ).with_for_update())
    if attachment is None:
        raise ApiError(404, "not_found", "未找到指定附件")
    if attachment.message_id is not None:
        raise ApiError(409, "portal.attachment_already_used", "已提交的附件不能单独删除")
    file_store.delete_after_commit(db, attachment.file_key)
    db.add(AuditEvent(
        tenant_id=membership.tenant_id,
        actor_user_id=membership.user_id,
        action="portal_attachment.deleted",
        details={"attachment_id": str(attachment.id), "filename": attachment.filename},
    ))
    db.delete(attachment)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
