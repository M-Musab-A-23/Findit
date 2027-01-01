from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from findit.ingest.chunk import make_chunks
from findit.ingest.normalize import normalize
from findit.ingest.parsers import Block, ParseError, csv, docx, html, pdf
from findit.ingest.worker import parse_checked, parse_fixture


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "e1"


def test_frozen_parsers_and_source_anchors():
    hashes = json.loads((FIXTURES / "sha256.json").read_bytes())
    for name, digest in hashes.items():
        assert sha256((FIXTURES / name).read_bytes()).hexdigest() == digest
    records = [json.loads(line) for line in (FIXTURES / "corpus.jsonl").read_bytes().splitlines()]
    normalized = set()
    for record in records:
        filename = f"{record['id']}.{record['format']}"
        blocks, _ = parse_fixture(record["format"], (FIXTURES / "inputs" / record["split"] / filename).read_bytes())
        mapped = [normalize(block) for block in blocks]
        display = "\n".join(block.display for block in blocks)
        normalized.add((record["split"], "\n".join(block.text for block in mapped)))
        chunks = make_chunks(mapped, record["id"], 1)
        assert chunks
        for chunk in chunks:
            assert 0 <= chunk.start < chunk.end <= len(display)
            assert chunk.start == chunk.span_map[0][0]
            assert chunk.end == chunk.span_map[-1][1]
            assert chunk.token_count <= 192
        if record["format"] == "pdf":
            assert blocks[0].display == record["text"]
            assert blocks[0].location["page"] == int(record["location"][1:])
        if record["format"] == "docx":
            assert blocks[0].display == record["text"]
            assert blocks[0].location["paragraph"] == 1
    assert len(normalized) == 22


def test_unicode_display_offsets_and_code_layout():
    block = Block("  Cafe\u0301\t  ready 😀  ", "paragraph")
    value = normalize(block)
    assert value.text == "Café ready 😀"
    assert block.display[slice(*value.spans[3])] == "e\u0301"
    assert normalize(Block("  x_y = C++\n", "code")).text == "  x_y = C++\n"


def test_html_does_not_return_active_or_hidden_text():
    blocks, _ = html.parse(b"<p>Hello</p><script>hidden script</script><div hidden>invisible</div><p>Done</p>")
    assert [block.display for block in blocks] == ["Hello", "Done"]


@pytest.mark.parametrize(("parser", "payload", "reason"), [
    (pdf.parse, b"%PDF-1.4\ninvalid", "malformed"),
    (docx.parse, b"invalid archive", "malformed"),
    (csv.parse, b"\n \n", "empty"),
    (csv.parse, b"\x00\x01binary", "binary_input"),
])
def test_malformed_inputs(parser, payload, reason):
    with pytest.raises(ParseError, match=reason):
        parser(payload)


def test_archive_path_is_rejected():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("../outside.txt", "ignore")
    with pytest.raises(ParseError, match="unsafe_archive"):
        docx.parse(output.getvalue())


def test_untrusted_and_mismatched_dispatch_fail_closed():
    with pytest.raises(ParseError, match="mime_mismatch"):
        parse_checked("pdf", "text/plain", b"plain text")
    with pytest.raises(ParseError, match="parser_isolation_unavailable"):
        parse_checked("pdf", "application/pdf", b"%PDF-1.4")
