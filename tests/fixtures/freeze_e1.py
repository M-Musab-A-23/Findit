"""Rebuild the sample documents from the frozen corpus and compare them with the stored ones."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import zipfile
from xml.sax.saxutils import escape


FIXTURE = Path(__file__).resolve().parent / "e1"
CORPUS_SHA = "33765bd0dd00ffb5b6753261bb164b0443c0bd84c41751781e4002162d60fa96"
QRELS_SHA = "6cbfdba7089dc819abc4d01440a356ffdfccdabab719b3f25efaeec81a8367ff"


def text_pdf(text: str, page: int) -> bytes:
    def stream(data: bytes) -> bytes:
        return f"<< /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"

    content = text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    kids = " ".join(f"{4 + index * 2} 0 R" for index in range(page))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {page} /Kids [{kids}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for index in range(page):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * index} 0 R >>".encode())
        objects.append(stream(b"BT /F1 12 Tf 72 720 Td (" + (content if index == page - 1 else b"") + b") Tj ET"))
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def text_docx(text: str) -> bytes:
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>' + escape(text) + '</w:t></w:r></w:p></w:body></w:document>',
    }
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, xml in sorted(parts.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 0  # the stored files were made on Windows
            archive.writestr(entry, xml.encode())
    return output.getvalue()


def frozen_files() -> dict[str, bytes]:
    corpus, qrels = [(FIXTURE / name).read_bytes() for name in ("corpus.jsonl", "evaluation/qrels.jsonl")]
    if (sha256(corpus).hexdigest(), sha256(qrels).hexdigest()) != (CORPUS_SHA, QRELS_SHA):
        raise ValueError("E1 freeze checksum mismatch")
    files = {"corpus.jsonl": corpus, "evaluation/qrels.jsonl": qrels}
    records = [json.loads(line) for line in corpus.splitlines()]
    if len(records) != 24 or len({(r["split"], r["text"]) for r in records}) != 22:
        raise ValueError("E1 fixture count mismatch")
    for record in records:
        extension = record["format"]
        text = record["text"]
        if extension == "pdf":
            payload = text_pdf(text, int(record["location"][1:]))
        elif extension == "docx":
            payload = text_docx(text)
        else:
            payload = text.encode()
        files[f"inputs/{record['split']}/{record['id']}.{extension}"] = payload
    return files


def write_fixture() -> None:
    target = FIXTURE
    files = frozen_files()
    files["sha256.json"] = (json.dumps({name: sha256(data).hexdigest() for name, data in files.items()},
                                      sort_keys=True, indent=2) + "\n").encode()
    for name, payload in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() != payload:
                raise ValueError(f"Existing fixture differs: {name}")
        else:
            with path.open("xb") as stream:
                stream.write(payload)


if __name__ == "__main__":
    write_fixture()
