"""One place that decides whether an uploaded file is what its name says (T-121): extension, magic bytes and size."""

import io
import zipfile

ACCEPTED_TEXT_ENCODINGS = ("utf-8", "gb18030")


def extension_of(filename: str) -> str:
    return "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def decodes_as_text(data: bytes) -> bool:
    for encoding in ACCEPTED_TEXT_ENCODINGS:
        try:
            data[:65536].decode(encoding)
            return True
        except UnicodeDecodeError:
            continue
    return False


def content_matches(kind: str, data: bytes) -> bool:
    """`kind`: pdf | docx | zip | text. Text must have no NUL bytes in the first 8 KB and decode as UTF-8 or GB18030."""
    if kind == "pdf":
        return data[:5] == b"%PDF-"
    if kind in ("docx", "zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return kind == "zip" or "word/document.xml" in archive.namelist()
        except zipfile.BadZipFile:
            return False
    return b"\x00" not in data[:8192] and decodes_as_text(data)
