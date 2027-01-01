"""Files exported by common tools must import with their text intact."""

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from findit.ingest.normalize import compact_spans, expand_spans, normalize
from findit.ingest.parsers import Block, ParseError, csv, docx, html, pdf
from findit.ingest.parsers.text import decode


PDF = (Path(__file__).resolve().parents[1] / "fixtures" / "e1" / "inputs" / "dev" / "D01.pdf").read_bytes()
MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def word(body, **parts):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         f'<Override PartName="/word/document.xml" ContentType="{MAIN}"/></Types>')
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                         f'2006/main"><w:body>{body}</w:body></w:document>')
        for name, content in parts.items():
            archive.writestr(name.replace("__", "/"), content)
    return output.getvalue()


def paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def shown(blocks):
    return [block.display for block in blocks]


def test_word_links_and_embedded_objects_are_ignored_not_rejected():
    data = word(paragraph("Visible text"), **{
        "word___rels__document.xml.rels": "<not even valid xml",
        "word__embeddings__Sheet1.xlsx": b"PK", "word__vbaProject.bin": b"macro",
    })
    blocks, _ = docx.parse(data)
    assert shown(blocks) == ["Visible text"]


def test_word_content_controls_and_tabs_are_read():
    control = f"<w:sdt><w:sdtPr/><w:sdtContent>{paragraph('Inside control')}</w:sdtContent></w:sdt>"
    tabbed = ("<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>Total</w:t><w:tab/><w:t>42</w:t></w:r></w:p>")
    blocks, _ = docx.parse(word(paragraph("First") + control + tabbed))
    assert shown(blocks) == ["First", "Inside control", "Total\t42"]


def test_word_main_part_limits_still_apply():
    with pytest.raises(ParseError, match="output_limit"):
        docx.parse(word(paragraph("a" * 5_000_000)))


def test_html_with_omitted_end_tags():
    items = "".join(f"<li>item {number}" for number in range(700))
    assert shown(html.parse(f"<ul>{items}</ul>".encode())[0]) == [f"item {number}" for number in range(700)]
    paragraphs = "".join(f"<p>para {number}" for number in range(700))
    assert len(html.parse(paragraphs.encode())[0]) == 700
    rows = "".join(f"<tr><td>a{number}<td>b{number}" for number in range(300))
    assert "a299" in "".join(shown(html.parse(f"<table>{rows}</table>".encode())[0]))


def test_html_nesting_and_hidden_text_survive_implied_ends():
    blocks, _ = html.parse(b"<ul><li>one<ul><li>inner</ul><li hidden>secret<li>two</ul><p hidden>gone<p>kept")
    assert shown(blocks) == ["one", "inner", "two", "kept"]


def test_csv_from_spreadsheets():
    blocks, warnings = csv.parse("name;city\nJosé;Málaga\n\nAna;Vigo;extra\n".encode("cp1252"))
    assert shown(blocks) == ["name;city", "José;Málaga\nAna;Vigo;extra"]
    assert blocks[1].location == {"row_start": 2, "row_end": 4, "header_row": 1}
    assert warnings == ["uneven_rows"]
    assert shown(csv.parse(b",b,b\n1,2,3\n")[0]) == [",b,b", "1,2,3"]


@pytest.mark.parametrize(("data", "text"), [
    ("héllo".encode("utf-16"), "héllo"), ("héllo".encode("cp1252"), "héllo"), ("ﷲ héllo".encode(), "ﷲ héllo"),
])
def test_text_encodings(data, text):
    assert decode(data) == text


def test_binary_data_is_still_rejected():
    for data in (b"\x89PNG\r\n\x1a\n\x00\x00", b"\xff\xd8\xff\xe0\x10JFIF\x01"):
        with pytest.raises(ParseError):
            decode(data)


def test_declared_html_encoding_is_used():
    page = '<meta charset="windows-1251"><p>Привет</p>'.encode("windows-1251")
    assert shown(html.parse(page)[0]) == ["Привет"]


def test_slightly_damaged_pdf_is_repaired():
    expected = shown(pdf.parse(PDF)[0])
    damaged = re.sub(rb"startxref\s+(\d+)", lambda match: b"startxref\n%d" % (int(match[1]) + 7), PDF)
    blocks, warnings = pdf.parse(damaged)
    assert shown(blocks) == expected and "repaired" in warnings
    assert shown(pdf.parse(b"\n" + PDF)[0]) == expected


@pytest.mark.parametrize("text", ["plain words", "  Cafe\u0301\t  ready 😀  ", "a\n\n b", "e\u0301" * 5, ""])
def test_compact_spans_round_trip(text):
    spans = normalize(Block(text, "paragraph")).spans
    assert expand_spans(compact_spans(spans)) == list(spans)
    assert expand_spans([list(pair) for pair in spans]) == list(spans)
