import io
import unittest
import zipfile
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from zhideck import portal_attachments
from zhideck.errors import ApiError


def docx_with_document(xml: bytes) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return output.getvalue()


def pdf_with_pages(*, has_text: bool = False, encrypted: bool = False) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    if has_text:
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 10 Tf 10 10 Td (Portal notes) Tj ET")
        page.replace_contents(stream)
    if encrypted:
        writer.encrypt("test-password")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class PortalAttachmentContentTests(unittest.TestCase):
    def test_upload_rejects_empty_oversized_unsupported_and_mismatched_files(self) -> None:
        cases = [
            ("notes.txt", b"", 422, "portal.attachment_empty"),
            ("notes.txt", b"x" * 33, 413, "portal.attachment_too_large"),
            ("notes", b"text", 422, "portal.attachment_type_unsupported"),
            ("notes.png", b"text", 422, "portal.attachment_type_unsupported"),
            ("notes.pdf", b"plain text", 422, "portal.attachment_content_invalid"),
        ]
        with patch.object(portal_attachments, "MAX_FILE_BYTES", 32):
            for filename, data, status, code in cases:
                with self.subTest(filename=filename, code=code), self.assertRaises(ApiError) as raised:
                    portal_attachments.validate_upload(filename, data)
                self.assertEqual((raised.exception.status_code, raised.exception.code), (status, code))

    def test_filename_normalization_rejects_empty_basename(self) -> None:
        self.assertEqual(portal_attachments.clean_filename("folder\\nested/ notes\x00.TXT "), "notes.TXT")
        with self.assertRaises(ApiError) as raised:
            portal_attachments.clean_filename("folder/ ... ")
        self.assertEqual(raised.exception.code, "portal.attachment_filename_invalid")

    def test_text_extraction_decodes_bom_and_legacy_chinese(self) -> None:
        text = "保单说明"
        for encoding in ("utf-8-sig", "gb18030"):
            with self.subTest(encoding=encoding):
                self.assertEqual(portal_attachments.extract_text(text.encode(encoding), "txt", len(text)), text)

    def test_text_extraction_distinguishes_bad_encoding_and_exhausted_budget(self) -> None:
        cases = [
            (b"\xff", 10, "portal.attachment_content_invalid"),
            (b"hello", 4, "portal.attachment_context_too_large"),
            (b"hello", 0, "portal.attachment_context_too_large"),
        ]
        for data, max_chars, code in cases:
            with self.subTest(data=data, max_chars=max_chars), self.assertRaises(ApiError) as raised:
                portal_attachments.extract_text(data, "markdown", max_chars)
            self.assertEqual(raised.exception.code, code)

    def test_docx_extracts_paragraph_text_and_enforces_context_budget(self) -> None:
        data = docx_with_document(
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b"<w:body><w:p><w:r><w:t>First</w:t></w:r></w:p><w:p><w:r><w:t>Second</w:t></w:r></w:p></w:body></w:document>"
        )
        self.assertEqual(portal_attachments.extract_text(data, "docx", 12), "First\nSecond")
        with self.assertRaises(ApiError) as raised:
            portal_attachments.extract_text(data, "docx", 11)
        self.assertEqual(raised.exception.code, "portal.attachment_context_too_large")

    def test_docx_rejects_invalid_xml_and_oversized_document_member(self) -> None:
        with patch.object(portal_attachments, "MAX_FILE_BYTES", 32):
            for xml in (b"<unclosed>", b"x" * 33):
                with self.subTest(xml=xml), self.assertRaises(ApiError) as raised:
                    portal_attachments.extract_text(docx_with_document(xml), "docx", 100)
                self.assertEqual(raised.exception.code, "portal.attachment_content_invalid")

    def test_pdf_extracts_text_and_enforces_context_budget(self) -> None:
        data = pdf_with_pages(has_text=True)
        self.assertEqual(portal_attachments.extract_text(data, "pdf", 12), "Portal notes")
        with self.assertRaises(ApiError) as raised:
            portal_attachments.extract_text(data, "pdf", 11)
        self.assertEqual(raised.exception.code, "portal.attachment_context_too_large")

    def test_pdf_reports_encrypted_empty_and_unreadable_documents(self) -> None:
        cases = [
            (pdf_with_pages(encrypted=True), "portal.attachment_pdf_encrypted"),
            (pdf_with_pages(), "portal.attachment_no_text"),
            (b"not a PDF", "portal.attachment_content_invalid"),
        ]
        for data, code in cases:
            with self.subTest(code=code), self.assertRaises(ApiError) as raised:
                portal_attachments.extract_text(data, "pdf", 100)
            self.assertEqual(raised.exception.code, code)
