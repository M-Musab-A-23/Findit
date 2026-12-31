"""Text extraction for approved fixture execution and future isolated workers."""

from io import BytesIO

from findit.ingest.parsers import Block, ParseError


PAGES = 500


def parse(data: bytes) -> tuple[list[Block], list[str]]:
    from pypdf.errors import PdfReadError

    # Readers accept a short preamble before the header, so allow the same.
    offset = data[:1024].find(b"%PDF-")
    if offset < 0:
        raise ParseError("mime_mismatch")
    data = data[offset:]
    try:
        return _extract(data, strict=True)
    except (PdfReadError, KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError) as error:
        if isinstance(error, ParseError):
            raise
    # Repair small structural errors the way common viewers do.
    try:
        blocks, warnings = _extract(data, strict=False)
    except (PdfReadError, KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError) as error:
        if isinstance(error, ParseError):
            raise
        raise ParseError("malformed") from error
    return blocks, ["repaired", *warnings]


def _extract(data: bytes, *, strict: bool) -> tuple[list[Block], list[str]]:
    from pypdf import PdfReader

    blocks = []
    warnings = []
    characters = 0
    pdf = PdfReader(BytesIO(data), strict=strict)
    if pdf.is_encrypted:
        raise ParseError("encrypted")
    if len(pdf.pages) > PAGES:
        raise ParseError("output_limit")
    for page, raw in enumerate(pdf.pages, 1):
        text = raw.extract_text().strip()
        characters += len(text)
        if characters > 2_000_000:
            raise ParseError("output_limit")
        if text:
            blocks.append(Block(text, "page", {"page": page}))
        else:
            warnings.append(f"empty_page:{page}")
    if not blocks:
        raise ParseError("no_text")
    return blocks, warnings
