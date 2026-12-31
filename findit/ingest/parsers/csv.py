import csv
from io import StringIO

from findit.ingest.parsers import Block, ParseError
from findit.ingest.parsers.text import decode


ROWS = 100_000


def parse(data: bytes) -> tuple[list[Block], list[str]]:
    text = decode(data)
    first = next((line for line in text.split("\n") if line.strip()), "")
    # Spreadsheets in many regions export semicolons or tabs.
    delimiter = max(",;\t|", key=first.count)

    def render(rows: list[list[str]]) -> str:
        output = StringIO(newline="")
        csv.writer(output, delimiter=delimiter, lineterminator="\n").writerows(rows)
        return output.getvalue()[:-1]

    blocks: list[Block] = []
    warnings: list[str] = []
    group: list[tuple[int, list[str]]] = []
    header: tuple[int, int] | None = None

    def flush():
        if group:
            blocks.append(Block(render([row for _, row in group]), "table_rows", {
                "row_start": group[0][0], "row_end": group[-1][0], "header_row": header[0],
            }))
            group.clear()

    try:
        for number, row in enumerate(csv.reader(StringIO(text, newline=""), delimiter=delimiter), 1):
            if not any(cell.strip() for cell in row):
                continue
            if number > ROWS or len(row) > 1000 or any(len(cell) > 32768 for cell in row):
                raise ParseError("output_limit")
            if header is None:
                header = number, len(row)
                blocks.append(Block(render([row]), "table_header", {"row_start": number, "row_end": number}))
                continue
            if len(row) != header[1] and not warnings:
                warnings.append("uneven_rows")
            group.append((number, row))
            if len(group) == 10:
                flush()
        flush()
    except csv.Error as error:
        raise ParseError("malformed") from error
    if header is None:
        raise ParseError("empty")
    return blocks, warnings
