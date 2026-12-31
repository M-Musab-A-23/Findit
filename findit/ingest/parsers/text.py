from findit.ingest.parsers import Block, ParseError


CONTROL = frozenset(map(chr, range(32))) - frozenset("\t\n\r\f\v\x1a\x1b")


def decode(data: bytes, declared: str | None = None) -> str:
    """Read UTF-8, UTF-16 with a byte order mark, then the declared or Windows Western encoding."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", *([declared] if declared else []), "cp1252"]
    for encoding in encodings:
        try:
            text = data.decode(encoding)
            break
        except (UnicodeError, LookupError):
            continue
    else:
        raise ParseError("bad_encoding")
    if "\x00" in text or (encoding != "utf-8-sig" and not CONTROL.isdisjoint(text)):
        raise ParseError("binary_input")
    if len(text) > 2_000_000:
        raise ParseError("output_limit")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse(data: bytes, markdown: bool = False) -> tuple[list[Block], list[str]]:
    text = decode(data)
    blocks: list[Block] = []
    warnings: list[str] = []
    heading: list[str] = []
    pending: list[str] = []
    start = 0
    fence: tuple[str, int] | None = None

    def flush(kind: str):
        if pending:
            blocks.append(Block("\n".join(pending), kind, {
                "line_start": start, "line_end": start + len(pending) - 1,
                "heading_path": [part for part in heading if part],
            }))
            pending.clear()

    for number, line in enumerate(text.split("\n"), 1):
        stripped = line.lstrip()
        mark = stripped[:1]
        count = len(stripped) - len(stripped.lstrip(mark)) if mark else 0
        if fence:
            pending.append(line)
            if mark == fence[0] and count >= fence[1] and not stripped[count:].strip():
                flush("code")
                fence = None
            continue
        if markdown and mark in {"`", "~"} and count >= 3:
            flush("paragraph")
            start = number
            pending.append(line)
            fence = mark, count
            continue
        if markdown and mark == "#" and 1 <= count <= 6 and stripped[count:count+1] == " ":
            flush("paragraph")
            while len(heading) < count:
                heading.append("")
            heading = heading[:count]
            heading[count - 1] = stripped[count:].strip()
            start = number
            pending.append(line)
            flush("heading")
            continue
        if not line.strip():
            flush("paragraph")
        else:
            if not pending:
                start = number
            pending.append(line)
    if fence:
        warnings.append("unclosed_fence")
    flush("code" if fence else "paragraph")
    if not blocks:
        raise ParseError("empty")
    if len(blocks) > 20_000:
        raise ParseError("output_limit")
    return blocks, warnings
