"""Deterministic primary terms, identifier aliases and display ranges."""

from dataclasses import dataclass
import re
import unicodedata


TOKENIZER = f"unicode-2/{unicodedata.unidata_version}"
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:(?:::|\.)[A-Za-z_][A-Za-z_0-9]*)+(?![A-Za-z0-9_])|[A-Za-z_][A-Za-z_0-9]*(?:\+\+|#)|[A-Za-z_][A-Za-z0-9_]*_[A-Za-z_0-9]*")
SUBPARTS = re.compile("[A-Za-z0-9]+")
# Plain text keeps names such as C# and C++ findable beside the bare word.
SYMBOL = re.compile(r"(?:\+\+|#)(?![A-Za-z0-9_#+])")


@dataclass(frozen=True, slots=True)
class Token:
    position: int
    term: str
    start: int
    end: int
    exact: str | None = None
    aliases: tuple[str, ...] = ()


def normalize_term(value: str) -> str:
    return unicodedata.normalize("NFC", value.casefold())


def _word(char: str) -> bool:
    return unicodedata.category(char)[0] in {"L", "M", "N"}


def tokenize(text: str, code: bool = False) -> list[Token]:
    terms = []
    index = 0
    while index < len(text):
        if code:
            ident = IDENTIFIER.match(text, index)
            if ident:
                literal = ident.group()
                term = normalize_term(literal)
                aliases = tuple(sorted({normalize_term(part) for part in SUBPARTS.findall(literal)} - {term}))
                terms.append(Token(len(terms), term, index, ident.end(), literal, aliases))
                index = ident.end()
                continue
        if not _word(text[index]):
            index += 1
            continue
        start = index
        index += 1
        while index < len(text):
            char = text[index]
            if _word(char) or (
                char in {"'", "’"} and index + 1 < len(text) and _word(text[index + 1])
            ):
                index += 1
            else:
                break
        literal = text[start:index]
        symbol = None if code or not literal.isascii() or literal[0].isdigit() else SYMBOL.match(text, index)
        aliases = (normalize_term(literal + symbol.group()),) if symbol else ()
        terms.append(Token(len(terms), normalize_term(literal), start, index, literal if code else None, aliases))
    return terms


def display_span(token: Token, offsets: tuple[tuple[int, int], ...]) -> tuple[int, int]:
    return offsets[token.start][0], offsets[token.end - 1][1]


INVARIANT = frozenset({"does", "news", "series", "species", "lens", "always", "perhaps", "whereas", "besides", "physics",
                       "mathematics", "politics", "economics", "statistics"})
WORD = re.compile("[a-z]{3,}")


def word_forms(term: str) -> tuple[str, ...]:
    """Return simple English singular or plural partners. Phrases and exclusions stay exact."""
    if not WORD.fullmatch(term) or term in INVARIANT:
        return ()
    if term.endswith("s") and not term.endswith(("ss", "us", "is")):
        if len(term) < 4:
            return ()
        if term.endswith("ies") and len(term) > 4:
            return (term[:-3] + "y",)
        if term.endswith(("sses", "xes", "zes", "ches", "shes")):
            return (term[:-2],)
        return (term[:-1],)
    if term.endswith("y") and term[-2] not in "aeiou":
        return (term[:-1] + "ies",)
    if term.endswith(("s", "x", "z", "ch", "sh")):
        return (term + "es",)
    return (term + "s",)


def prose_parts(literal: str) -> tuple[str, ...]:
    """Split a dotted, underscored or symbol term the way plain text is indexed."""
    parts = tuple(token.term for token in tokenize(literal))
    # A single part means only a symbol was dropped, and those names are indexed whole.
    return parts if len(parts) > 1 else ()
