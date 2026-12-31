"""Read text from PowerPoint and Excel files. Links, macros and embedded objects are never opened."""

from io import BytesIO
import posixpath
from zipfile import BadZipFile, ZipFile

from findit.ingest.parsers import Block, ParseError


A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
PART_LIMIT = 40 * 1024 * 1024
ROWS = 20_000
ROW_GROUP = 10


class Package:
    def __init__(self, archive: ZipFile):
        self.archive = archive
        self.entries = {entry.filename.casefold(): entry for entry in archive.infolist()}
        self.expanded = 0

    def xml(self, name: str):
        from defusedxml import ElementTree
        entry = self.entries.get(name.casefold())
        if entry is None:
            return None
        self.expanded += entry.file_size
        if self.expanded > 3 * PART_LIMIT or entry.file_size > PART_LIMIT or entry.flag_bits & 1:
            raise ParseError("output_limit")
        with self.archive.open(entry) as stream:
            return ElementTree.fromstring(stream.read(PART_LIMIT + 1), forbid_dtd=True)

    def targets(self, part: str) -> dict[str, tuple[str, str]]:
        """Map relationship ids of one part to their type and the part inside the package they name."""
        folder, name = posixpath.split(part)
        tree = self.xml(f"{folder}/_rels/{name}.rels")
        found = {}
        for item in () if tree is None else tree.iter(PACKAGE + "Relationship"):
            if item.get("TargetMode") != "External":
                target = item.get("Target", "")
                path = target[1:] if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
                found[item.get("Id", "")] = item.get("Type", "").rsplit("/", 1)[-1], path
        return found


def parse(data: bytes, extension: str) -> tuple[list[Block], list[str]]:
    from defusedxml.common import DefusedXmlException
    from xml.etree.ElementTree import ParseError as XmlError
    try:
        with ZipFile(BytesIO(data)) as archive:
            package = Package(archive)
            blocks = _slides(package) if extension == "pptx" else _sheets(package)
    except (BadZipFile, XmlError, DefusedXmlException, NotImplementedError, RuntimeError, EOFError) as error:
        raise ParseError("malformed") from error
    if not blocks:
        raise ParseError("no_text")
    return blocks, []


def _paragraphs(tree) -> str:
    lines = ("".join(run.text or "" for run in paragraph.iter(A + "t")) for paragraph in tree.iter(A + "p"))
    return "\n".join(line for line in lines if line.strip())


def _slides(package: Package) -> list[Block]:
    deck = package.xml("ppt/presentation.xml")
    if deck is None:
        raise ParseError("mime_mismatch")
    targets = package.targets("ppt/presentation.xml")
    blocks = []
    for number, slide in enumerate(deck.iter(P + "sldId"), 1):
        _, part = targets.get(slide.get(R + "id", ""), ("", ""))
        tree = package.xml(part) if part else None
        if tree is None:
            continue
        notes = [path for kind, path in package.targets(part).values() if kind == "notesSlide"]
        texts = [_paragraphs(tree)] + [_paragraphs(note) for path in notes if (note := package.xml(path)) is not None]
        text = "\n".join(filter(None, texts))
        # A notes page usually repeats only the slide number.
        if text.strip() and text.strip() != str(number):
            blocks.append(Block(text, "slide", {"slide": number}))
    return blocks


def _sheets(package: Package) -> list[Block]:
    book = package.xml("xl/workbook.xml")
    if book is None:
        raise ParseError("mime_mismatch")
    shared_tree = package.xml("xl/sharedStrings.xml")
    shared = [] if shared_tree is None else ["".join(text.text or "" for text in item.iter(S + "t"))
                                             for item in shared_tree.iter(S + "si")]
    targets = package.targets("xl/workbook.xml")
    blocks, total = [], 0

    def value(cell) -> str:
        if cell.get("t") == "inlineStr":
            return "".join(text.text or "" for text in cell.iter(S + "t"))
        raw = cell.findtext(S + "v") or ""
        if cell.get("t") == "s":
            return shared[int(raw)] if raw.isdigit() and int(raw) < len(shared) else ""
        return raw

    for sheet in book.iter(S + "sheet"):
        name = sheet.get("name", "")
        _, part = targets.get(sheet.get(R + "id", ""), ("", ""))
        tree = package.xml(part) if part else None
        group: list[tuple[int, str]] = []

        def flush():
            if group:
                blocks.append(Block("\n".join(text for _, text in group), "table_rows",
                                    {"sheet": name, "row_start": group[0][0], "row_end": group[-1][0]}))
                group.clear()

        for order, row in enumerate(() if tree is None else tree.iter(S + "row"), 1):
            if total >= ROWS:
                break
            cells = [text for cell in row.iter(S + "c") if (text := value(cell).strip())]
            if cells:
                total += 1
                number = row.get("r", "")
                group.append((int(number) if number.isdigit() else order, ", ".join(cells)))
            if len(group) == ROW_GROUP:
                flush()
        flush()
    return blocks
