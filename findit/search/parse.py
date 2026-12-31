"""Parse the bounded Findit query grammar with explicit hard clauses."""

from dataclasses import dataclass

from findit.search.tokens import prose_parts, tokenize, word_forms


@dataclass(frozen=True, slots=True)
class Query:
    terms: tuple[str, ...]
    phrases: tuple[tuple[str, ...], ...]
    literals: tuple[str, ...]
    excluded: tuple[str, ...]
    intent: str
    code_phrases: tuple[tuple[str, ...], ...] = ()

    @property
    def matched_terms(self) -> frozenset[str]:
        """Every indexed token that can satisfy this query, for highlights and evidence."""
        words = set(self.terms)
        for term in self.terms:
            words.update(word_forms(term))
            words.update(prose_parts(term))
        for phrase in self.phrases + self.code_phrases:
            words.update(phrase)
        return frozenset(words)


def _delimited(text: str, index: int) -> tuple[str, int] | None:
    """Read a closed quoted clause, or return None when the mark is ordinary text."""
    mark, content = text[index], []
    index += 1
    while index < len(text):
        if text[index] == "\\" and index + 1 < len(text) and text[index + 1] in {mark, "\\"}:
            content.append(text[index + 1])
            index += 2
        elif text[index] == mark:
            return "".join(content), index + 1
        else:
            content.append(text[index])
            index += 1
    return None


def parse_query(value: str, has_filters: bool = False) -> Query:
    text = value.strip()
    if not 1 <= len(text) <= 512 or any(ord(c) < 32 and not c.isspace() for c in text):
        raise ValueError("invalid_query_length")
    words, excluded, literals, phrases, code_phrases = [], [], [], [], []
    index = 0
    count = 0
    while index < len(text):
        starts_clause = index == 0 or text[index - 1].isspace()
        negative = starts_clause and text[index] == "-" and index + 1 < len(text) and not text[index + 1].isspace()
        if negative:
            index += 1
        if text[index].isspace():
            index += 1
            continue
        if text[index] in {'"', "`"}:
            # A mark inside a word or without a partner, as in 5" pipe, is plain text.
            clause = _delimited(text, index) if starts_clause else None
            if clause is None:
                index += 1
                continue
            word, end = clause
            if negative:
                raise ValueError("negative_clauses_require_words")
            if text[index] == '"':
                terms = tuple(token.term for token in tokenize(word))
                if terms:
                    if len(terms) > 12 or len(phrases) >= 4:
                        raise ValueError("phrase_limit")
                    phrases.append(terms)
                    code_phrases.append(tuple(token.term for token in tokenize(word, code=True)))
                    count += len(terms)
                index = end
                continue
            parts = tokenize(word, code=True)
            if len(parts) == 1 and parts[0].exact == word:
                literals.append(word)
                count += 1
                index = end
                continue
            index += 1
            continue
        end = index
        while end < len(text) and not text[end].isspace() and text[end] not in {'"', "`"}:
            end += 1
        terms = [token.term for token in tokenize(text[index:end], code=True)]
        index = end
        count += len(terms)
        if negative:
            if len(terms) != 1:
                raise ValueError("negative_clauses_require_words")
            excluded.extend(terms)
        else:
            words.extend(terms)
    if count > 32:
        raise ValueError("too_many_words")
    if not (words or phrases or literals):
        raise ValueError("only_exclusions" if excluded else "no_search_words")
    if literals:
        intent = "code"
    elif phrases:
        intent = "phrase"
    elif has_filters:
        intent = "source_specific"
    elif text.endswith("?") or text.partition(" ")[0].casefold() in {"how", "what", "why", "where", "which", "when", "who"}:
        intent = "question"
    else:
        intent = "keyword"
    return Query(tuple(sorted(set(words))), tuple(phrases), tuple(sorted(set(literals))), tuple(sorted(set(excluded))), intent,
                 tuple(code_phrases))
