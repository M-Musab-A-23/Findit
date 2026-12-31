"""Dispatch checked parser inputs for frozen fixtures and isolated workers."""

from enum import Enum

from findit.ingest.parsers import ParseError, csv, docx, html, pdf, text


class ParseScope(Enum):
    TRUSTED_FIXTURE = "trusted_fixture"


MEDIA_TYPES = {
    "txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "html": "text/html",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def parse_fixture(extension: str, data: bytes):
    return parse_checked(extension, MEDIA_TYPES[extension], data, scope=ParseScope.TRUSTED_FIXTURE)


def parse_checked(extension: str, media_type: str, data: bytes, *, scope: ParseScope | None = None):
    if extension not in MEDIA_TYPES:
        raise ParseError("unsupported_format")
    if media_type.partition(";")[0].strip().lower() != MEDIA_TYPES[extension]:
        raise ParseError("mime_mismatch")
    if len(data) > 10 * 1024 * 1024:
        raise ParseError("upload_limit")
    if scope is not ParseScope.TRUSTED_FIXTURE:
        raise ParseError("parser_isolation_unavailable")
    return parse_sandboxed(extension, media_type, data)


def parse_sandboxed(extension: str, media_type: str, data: bytes):
    if extension not in MEDIA_TYPES:
        raise ParseError("unsupported_format")
    if media_type.partition(";")[0].strip().lower() != MEDIA_TYPES[extension]:
        raise ParseError("mime_mismatch")
    if len(data) > 10 * 1024 * 1024:
        raise ParseError("upload_limit")
    if extension in {"txt", "md"}:
        return text.parse(data, markdown=extension == "md")
    return {"pdf": pdf, "docx": docx, "csv": csv, "html": html}[extension].parse(data)
