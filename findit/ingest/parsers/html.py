from html.parser import HTMLParser
import re

from findit.ingest.parsers import Block, ParseError
from findit.ingest.parsers.text import decode


DROP = {"script", "style", "template", "nav", "footer", "iframe", "form", "noscript"}
BLOCK = {"title", "p", "li", "pre", "article", "section", "div", "h1", "h2", "h3", "h4", "h5", "h6", "br"}
DEPTH = 512
CELL = frozenset({"td", "th"})
# Browsers close these elements themselves: tag -> (elements it ends, containers it cannot reach past).
IMPLIED = {
    "li": ({"li"}, {"ul", "ol", "menu"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", *CELL}, {"table"}), "td": (CELL, {"tr", "table"}), "th": (CELL, {"tr", "table"}),
    "tbody": ({"thead", "tbody", "tr", *CELL}, {"table"}), "tfoot": ({"thead", "tbody", "tr", *CELL}, {"table"}),
    "option": ({"option"}, {"select"}),
}
ENDS_P = {"p", "div", "ul", "ol", "dl", "table", "pre", "blockquote", "section", "article", "header", "footer",
          "h1", "h2", "h3", "h4", "h5", "h6", "hr", "form", "nav", "li"}
HOLDS_P = {"div", "td", "th", "li", "dd", "section", "article", "blockquote", "body", "button"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class StaticText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.pending: list[str] = []
        self.blocks: list[Block] = []
        self.line = 1

    def flush(self):
        value = "".join(self.pending).strip()
        self.pending.clear()
        if value:
            self.blocks.append(Block(value, "paragraph", {"line_start": self.line, "line_end": self.getpos()[0]}))
            if len(self.blocks) > 20_000:
                raise ParseError("output_limit")

    def _end_implied(self, targets, containers):
        found = None
        for index in range(len(self.stack)-1, -1, -1):
            if self.stack[index][0] in targets:
                found = index
            elif self.stack[index][0] in containers:
                break
        if found is not None:
            if not self.stack[-1][1]:
                self.flush()
            del self.stack[found:]

    def handle_starttag(self, tag, attrs):
        if tag in ENDS_P:
            self._end_implied({"p"}, HOLDS_P)
        if tag in IMPLIED:
            self._end_implied(*IMPLIED[tag])
        ignored = bool(self.stack and self.stack[-1][1])
        if not ignored and (tag in BLOCK or tag in DROP):
            self.flush()
        disabled = ignored or tag in DROP or any(name == "hidden" for name, _ in attrs)
        if tag not in VOID:
            self.stack.append((tag, disabled))
            if len(self.stack) > DEPTH:
                raise ParseError("output_limit")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack)-1, -1, -1):
            if self.stack[index][0] == tag:
                if not self.stack[-1][1] and tag in BLOCK:
                    self.flush()
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not self.stack or not self.stack[-1][1]:
            if not self.pending:
                self.line = self.getpos()[0]
            self.pending.append(data)


def parse(data: bytes) -> tuple[list[Block], list[str]]:
    parser = StaticText()
    declared = re.search(rb"""charset\s*=\s*["']?\s*([A-Za-z0-9_-]{2,20})""", data[:2048], re.IGNORECASE)
    parser.feed(decode(data, declared[1].decode("ascii")
                       if declared and not declared[1].lower().startswith(b"utf") else None))
    parser.close()
    parser.flush()
    if not parser.blocks:
        raise ParseError("empty")
    return parser.blocks, []
