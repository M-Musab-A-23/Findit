"""Produce bounded evidence chunks with absolute display-text locations."""

from dataclasses import dataclass
from hashlib import sha256
import re
from typing import Iterator

from findit.ingest.normalize import Normalized
from findit.ingest.parsers import Block, ParseError
from findit.store.catalog import derived_id


CHUNKER = "structure-192-32-v1"
MAX_CHUNKS = 20_000
TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*|_+|[^\w\s]", flags=re.UNICODE)


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_id: str
    seq: int
    start: int
    end: int
    normalized_text: str
    token_count: int
    location: dict
    hash: str
    span_map: tuple[tuple[int, int], ...]


def _pack(blocks: list[Normalized]) -> list[Normalized]:
    packed: list[Normalized] = []
    for incoming in blocks:
        previous = packed[-1] if packed else None
        if not previous or previous.block.kind != "paragraph" or incoming.block.kind != "paragraph":
            packed.append(incoming)
            continue
        first, second = previous.block.location, incoming.block.location
        if (first.get("page") != second.get("page")
            or first.get("heading_path") != second.get("heading_path")
            or not previous.text or not incoming.text
            or sum(1 for _ in TOKEN.finditer(previous.text + " " + incoming.text)) > 192):
            packed.append(incoming)
            continue
        separator = len(previous.block.display)
        display = previous.block.display + "\n" + incoming.block.display
        location = first | {key: value for key, value in second.items() if key.endswith("_end")}
        spans = previous.spans + ((separator, separator + 1),) + tuple(
            (start + separator + 1, end + separator + 1) for start, end in incoming.spans
        )
        packed[-1] = Normalized(Block(display, "paragraph", location),
                                previous.text + " " + incoming.text, spans)
    return packed


def make_chunks(blocks: list[Normalized], did: str, version: int) -> list[Chunk]:
    return list(iter_chunks(blocks, did, version))


def iter_chunks(blocks: list[Normalized], did: str, version: int) -> Iterator[Chunk]:
    """Yield one chunk at a time so a long document does not hold every span map in memory."""
    offset = 0
    seq = 0
    for block in _pack(blocks):
        tokens = list(TOKEN.finditer(block.text))
        left = 0
        while left < len(tokens):
            if seq >= MAX_CHUNKS:
                raise ParseError("document_too_long")
            right = min(left + 192, len(tokens))
            if right < len(tokens):
                for boundary in range(right, left + 96, -1):
                    gap = block.text[tokens[boundary - 1].end():tokens[boundary].start()]
                    token = tokens[boundary - 1].group()
                    if "\n" in gap or (block.block.kind != "code" and token in {".", "!", "?"}):
                        right = boundary
                        break
            begin = 0 if left == 0 else tokens[left].start()
            finish = len(block.text) if right == len(tokens) else tokens[right-1].end()
            spans = tuple((offset + a, offset + b) for a, b in block.spans[begin:finish])
            snippet = block.text[begin:finish]
            digest = sha256(snippet.encode()).hexdigest()
            loc = dict(block.block.location)
            if block.block.kind == "code":
                base = loc.get("line_start", 1)
                loc["line_start"] = base + block.block.display.count("\n", 0, spans[0][0] - offset)
                loc["line_end"] = base + block.block.display.count("\n", 0, spans[-1][1] - offset)
            yield Chunk(derived_id([did, version, CHUNKER, seq, digest]), seq,
                        spans[0][0], spans[-1][1], snippet, right-left, loc, digest, spans)
            seq += 1
            if right == len(tokens):
                break
            left = right - 32
        offset += len(block.block.display) + 1
