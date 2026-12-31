"""Normalize extracted text while retaining display ranges for citations."""

from dataclasses import dataclass
import unicodedata

from findit.ingest.parsers import Block


@dataclass(frozen=True, slots=True)
class Normalized:
    block: Block
    text: str
    spans: tuple[tuple[int, int], ...]


def normalize(block: Block) -> Normalized:
    display = block.display
    parts: list[str] = []
    spans: list[tuple[int, int]] = []
    index = 0
    preserve = block.kind in {"code", "table_header", "table_rows", "table_cell"}
    while index < len(display):
        start = index
        index += 1
        if not preserve and display[start].isspace():
            while index < len(display) and display[index].isspace():
                index += 1
            if not parts or index == len(display):
                continue
            unit = " "
        else:
            while index < len(display):
                following = display[index]
                if following.isspace():
                    break
                current = display[start:index]
                if not unicodedata.category(following).startswith("M") and (
                    unicodedata.normalize("NFC", current + following)
                    == unicodedata.normalize("NFC", current) + unicodedata.normalize("NFC", following)
                ):
                    break
                index += 1
            unit = unicodedata.normalize("NFC", display[start:index])
        parts.append(unit)
        spans.extend([(start, index)] * len(unit))
    return Normalized(block, "".join(parts), tuple(spans))


def language_hint(text: str) -> str:
    scripts = {"LATIN": 0, "CYRILLIC": 0, "ARABIC": 0, "CJK": 0}
    for char in text:
        if char.isalpha():
            script = unicodedata.name(char, "").partition(" ")[0]
            if script in scripts:
                scripts[script] += 1
    # A script hint is deliberately separate from a language classification.
    total = sum(scripts.values())
    dominant = max(scripts, key=scripts.get)
    return dominant.lower() if total >= 12 and scripts[dominant] / total >= 0.85 else "und"


def compact_spans(spans) -> dict:
    """Store display ranges as runs: [start, count] for single characters, else [start, end, repeats]."""
    runs: list[list[int]] = []
    for start, end in spans:
        last = runs[-1] if runs else None
        if end == start + 1 and last and len(last) == 2 and last[0] + last[1] == start:
            last[1] += 1
        elif end == start + 1:
            runs.append([start, 1])
        elif last and len(last) == 3 and last[:2] == [start, end]:
            last[2] += 1
        else:
            runs.append([start, end, 1])
    return {"runs": runs}


def expand_spans(stored) -> list[tuple[int, int]]:
    """Read compact runs and the plain pair lists written by earlier versions."""
    if isinstance(stored, list):
        return [tuple(pair) for pair in stored]
    spans: list[tuple[int, int]] = []
    for run in stored["runs"]:
        if len(run) == 2:
            spans.extend((position, position + 1) for position in range(run[0], run[0] + run[1]))
        else:
            spans.extend([(run[0], run[1])] * run[2])
    return spans
