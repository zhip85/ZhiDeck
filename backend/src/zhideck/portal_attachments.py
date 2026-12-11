"""Private employee-portal attachments (T-148). Files are context for one chat turn, never knowledge-base documents."""

import io
import logging
import re
import zipfile
import zlib
from uuid import UUID, uuid4
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from zhideck import file_store, malware, object_store
from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.file_types import content_matches
from zhideck.models import AuditEvent, Membership
from zhideck.models.conversations import Message
from zhideck.models.portal_attachments import PortalAttachment

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_MESSAGE = 5
EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".md": "markdown"}
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_XML_TEXT = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"


def clean_filename(raw: str) -> str:
    filename = raw.replace("\\", "/").rsplit("/", 1)[-1]
    filename = _CONTROL_CHARS.sub("", filename).strip().strip(".")
    if not filename:
        raise ApiError(422, "portal.attachment_filename_invalid", "文件名无效")
    return filename[:200]


def validate_upload(filename: str, data: bytes) -> str:
    if not data:
        raise ApiError(422, "portal.attachment_empty", "不能上传空文件")
    if len(data) > MAX_FILE_BYTES:
        raise ApiError(413, "portal.attachment_too_large", "单个附件不能超过 10 MB")
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    file_format = EXTENSIONS.get(extension)
    if file_format is None:
        raise ApiError(422, "portal.attachment_type_unsupported", "仅支持 PDF、DOCX、TXT 和 Markdown 文件")
    kind = file_format if file_format in ("pdf", "docx") else "text"
    if not content_matches(kind, data):
        raise ApiError(422, "portal.attachment_content_invalid", "文件内容与扩展名不符或文件已损坏")
    return file_format


def _is_usable_scan_status(status: str) -> bool:
    return status == "clean" or (
        status == "skipped" and settings.malware_scanner == "off" and settings.allow_unscanned_portal_attachments
    )


def store_upload(db: Session, membership: Membership, filename: str, data: bytes) -> PortalAttachment:
    filename = clean_filename(filename)
    file_format = validate_upload(filename, data)
    try:
        result = malware.scan(data)
    except malware.ScannerUnavailable as exc:
        raise ApiError(503, "portal.attachment_scan_unavailable", "病毒扫描服务暂不可用，请稍后重试") from exc
    if result.status == "infected":
        raise ApiError(422, "portal.attachment_scan_rejected", "附件未通过安全扫描，无法上传")
    if not _is_usable_scan_status(result.status):
        raise ApiError(503, "portal.attachment_scan_unavailable", "未能完成病毒扫描，暂不能上传附件")

    from zhideck.api.common import lock_tenant
    from zhideck.documents import ensure_storage

    lock_tenant(db, membership.tenant_id)
    ensure_storage(db, membership.tenant_id, len(data))
    attachment_id = uuid4()
    key = object_store.tenant_key(membership.tenant_id, "portal_attachments", membership.user_id, attachment_id)
    try:
        file_store.save(key, data)
    except object_store.ObjectStoreError as exc:
        raise ApiError(503, "portal.attachment_storage_unavailable", "附件存储暂不可用，请稍后重试") from exc
    attachment = PortalAttachment(
        id=attachment_id,
        tenant_id=membership.tenant_id,
        owner_user_id=membership.user_id,
        file_key=key,
        filename=filename,
        format=file_format,
        size_bytes=len(data),
        scan_status=result.status,
    )
    db.add(attachment)
    db.add(AuditEvent(
        tenant_id=membership.tenant_id,
        actor_user_id=membership.user_id,
        action="portal_attachment.uploaded",
        details={
            "attachment_id": str(attachment.id), "filename": filename, "size_bytes": str(len(data)),
            "scan_status": result.status,
        },
    ))
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        try:
            file_store.delete(key)
        except OSError:
            logger.exception("Could not remove uncommitted portal attachment %s", attachment.id)
        raise
    if result.status == "skipped":
        logger.info("Portal attachment %s malware scan skipped because scanning is disabled", attachment_id)
    return attachment


def load_for_chat(db: Session, membership: Membership, attachment_ids: list[UUID], max_chars: int) -> tuple[str, list[PortalAttachment]]:
    if not attachment_ids:
        return "", []
    if len(attachment_ids) > MAX_ATTACHMENTS_PER_MESSAGE or len(set(attachment_ids)) != len(attachment_ids):
        raise ApiError(422, "portal.attachment_count_invalid", "每条消息最多添加 5 个不同附件")
    rows = list(db.scalars(select(PortalAttachment).where(
        PortalAttachment.id.in_(attachment_ids),
        PortalAttachment.tenant_id == membership.tenant_id,
        PortalAttachment.owner_user_id == membership.user_id,
    ).with_for_update()))
    attachments = {row.id: row for row in rows}
    if len(attachments) != len(attachment_ids):
        raise ApiError(404, "not_found", "未找到指定附件")
    ordered = [attachments[attachment_id] for attachment_id in attachment_ids]
    if any(row.message_id is not None for row in ordered):
        raise ApiError(409, "portal.attachment_already_used", "该附件已随其他消息提交，请重新上传")
    if any(not _is_usable_scan_status(row.scan_status) for row in ordered):
        raise ApiError(409, "portal.attachment_scan_required", "附件尚未通过安全扫描")

    sections = ["以下内容来自员工本轮上传的附件，仅作为参考资料："]
    used = len("\n\n".join(sections))
    for row in ordered:
        try:
            data = file_store.read(row.file_key)
        except FileNotFoundError as exc:
            raise ApiError(409, "portal.attachment_missing", "附件已不可用，请重新上传") from exc
        text = extract_text(data, row.format, max_chars - used)
        section = f"\n\n--- {row.filename} ---\n{text}"
        used += len(section)
        if used > max_chars:
            raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
        sections.append(section)
    return "\n".join(sections), ordered


def extract_text(data: bytes, file_format: str, max_chars: int) -> str:
    if max_chars <= 0:
        raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
    if file_format in ("txt", "markdown"):
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ApiError(422, "portal.attachment_content_invalid", "文本附件编码不受支持")
        if len(text) > max_chars:
            raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
        return text

    if file_format == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > MAX_FILE_BYTES:
                    raise ApiError(422, "portal.attachment_content_invalid", "DOCX 文档内容过大")
                with archive.open(info) as document:
                    xml = document.read(MAX_FILE_BYTES + 1)
                if len(xml) > MAX_FILE_BYTES:
                    raise ApiError(422, "portal.attachment_content_invalid", "DOCX 文档内容过大")
                root = ElementTree.fromstring(xml)
        except (KeyError, OSError, RuntimeError, zlib.error, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise ApiError(422, "portal.attachment_content_invalid", "无法读取 DOCX 文档内容") from exc
        text = "\n".join(node.text or "" for node in root.iter(_XML_TEXT))
        if len(text) > max_chars:
            raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
        return text

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ApiError(422, "portal.attachment_pdf_encrypted", "暂不支持加密 PDF")
        parts: list[str] = []
        size = 0
        for page in reader.pages:
            part = page.extract_text() or ""
            size += len(part)
            if size > max_chars:
                raise ApiError(422, "portal.attachment_context_too_large", "附件内容超过智能体本轮输入上限，请减少附件或内容")
            parts.append(part)
    except PdfReadError as exc:
        raise ApiError(422, "portal.attachment_content_invalid", "无法读取 PDF 文档内容") from exc
    text = "\n".join(parts)
    if not text.strip():
        raise ApiError(422, "portal.attachment_no_text", "PDF 未提取到文本内容，不支持扫描件或纯图片 PDF")
    return text


def link_to_message(attachments: list[PortalAttachment], message: Message) -> None:
    for attachment in attachments:
        attachment.message_id = message.id
