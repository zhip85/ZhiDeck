from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class PortalAttachmentEntry(BaseModel):
    id: UUID
    filename: str
    format: Literal["pdf", "docx", "txt", "markdown"]
    size_bytes: int
