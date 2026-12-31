"""Read bounded OPC text parts without extracting archives to disk."""

from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from findit.ingest.parsers import Block, ParseError


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LIMIT = 40 * 1024 * 1024


def _content(parent):
    """Yield direct children, looking inside content controls and custom XML wrappers."""
    for child in parent:
        if child.tag == W + "sdt":
            inner = child.find(W + "sdtContent")
            if inner is not None:
                yield from _content(inner)
        elif child.tag in {W + "customXml", W + "ins", W + "smartTag"}:
            yield from _content(child)
        else:
            yield child


def _text(paragraph) -> str:
    marks = {W + "tab": "\t", W + "br": "\n", W + "cr": "\n", W + "noBreakHyphen": "-"}
    return "".join(child.text or "" if child.tag == W + "t" else marks.get(child.tag, "")
                   for child in _runs(paragraph))


def _runs(element):
    """Walk text in order, skipping property lists whose tab stops are not text."""
    for child in element:
        if child.tag in {W + "pPr", W + "rPr"}:
            continue
        yield child
        yield from _runs(child)


def parse(data: bytes) -> tuple[list[Block], list[str]]:
    from defusedxml import ElementTree as safe_xml
    from defusedxml.common import DefusedXmlException
    from xml.etree.ElementTree import ParseError as XmlParseError

    def xml(blob):
        return safe_xml.fromstring(blob, forbid_dtd=True, forbid_entities=True, forbid_external=True)

    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 4096:
                raise ParseError("output_limit")
            accepted = {}
            expanded = 0
            for entry in entries:
                name = entry.filename
                path = PurePosixPath(name)
                lowered = name.casefold()
                if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name or lowered in accepted:
                    raise ParseError("unsafe_archive")
                accepted[lowered] = entry
            for required in ("[content_types].xml", "word/document.xml"):
                if required not in accepted:
                    raise ParseError("mime_mismatch")
            def part(name):
                # Only these parts are ever opened. Links, macros and embedded objects are never read.
                nonlocal expanded
                entry = accepted[name]
                expanded += entry.file_size
                if (expanded > LIMIT or entry.file_size > 100 * max(1, entry.compress_size)
                        or entry.flag_bits & 1):
                    raise ParseError("output_limit")
                with archive.open(accepted[name]) as stream:
                    payload = stream.read(accepted[name].file_size + 1)
                if len(payload) != accepted[name].file_size:
                    raise ParseError("malformed")
                return xml(payload)

            types = part("[content_types].xml")
            if not any(
                node.get("PartName") == "/word/document.xml"
                and node.get("ContentType") == "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
                for node in types
            ):
                raise ParseError("mime_mismatch")
            body = part("word/document.xml").find(W + "body")
            if body is None:
                raise ParseError("malformed")
    except (BadZipFile, XmlParseError, DefusedXmlException, NotImplementedError) as error:
        raise ParseError("malformed") from error

    blocks = []
    for number, element in enumerate(_content(body), 1):
        if element.tag == W + "p":
            text = _text(element)
            style = element.find(f"{W}pPr/{W}pStyle")
            style_name = style.get(W + "val", "") if style is not None else ""
            if text.strip():
                blocks.append(Block(text, "heading" if style_name.lower().startswith("heading") else "paragraph",
                                    {"paragraph": number, "style": style_name}))
        elif element.tag == W + "tbl":
            for row_number, row in enumerate((e for e in _content(element) if e.tag == W + "tr"), 1):
                for col_number, cell in enumerate((e for e in _content(row) if e.tag == W + "tc"), 1):
                    text = "\n".join(_text(p) for p in cell.iter(W + "p"))
                    if text.strip():
                        blocks.append(Block(text, "table_cell", {"table": number, "row": row_number, "column": col_number}))
    if not blocks:
        raise ParseError("empty")
    if len(blocks) > 20_000 or sum(len(block.display) for block in blocks) > 2_000_000:
        raise ParseError("output_limit")
    return blocks, []
