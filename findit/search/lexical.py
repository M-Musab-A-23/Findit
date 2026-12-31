"""Rank postings across authorized snapshot readers."""

from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass, field
from heapq import nsmallest
from time import monotonic

from findit.index.reader import Reader
from findit.search.parse import Query
from findit.search.scoring import bm25, phrase_starts, tfidf
from findit.search.tokens import prose_parts, word_forms


@dataclass(frozen=True, slots=True)
class Filters:
    formats: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    from_date: str | None = None
    to_date: str | None = None
    added_from: str | None = None
    documents: frozenset[str] | None = None

    def accepts(self, row) -> bool:
        day = row["published_at"][:10] if row["published_at"] else None
        return (
            (not self.formats or row["format"] in self.formats)
            and (not self.sources or any(
                name.casefold() in row["source_label"].casefold() for name in self.sources))
            and (self.documents is None or row["did"] in self.documents)
            and (not self.languages or row["language"] in self.languages)
            and (not self.from_date or day is not None and day >= self.from_date)
            and (not self.to_date or day is not None and day <= self.to_date)
        )


@dataclass(frozen=True, slots=True)
class Ranked:
    cid: str
    gid: str
    metadata: dict
    score: float
    evidence: tuple[dict, ...] = ()
    score_kind: str = "bm25"
    ranks: dict[str, int] = field(default_factory=dict)


def _union(db, token):
    primary = dict(Reader.positions(db, "primary", token))
    for ordinal, aliases in Reader.positions(db, "alias", token):
        primary[ordinal] = tuple(sorted(set(primary.get(ordinal, ())).union(aliases)))
    return primary


def _starts(db, terms: tuple[str, ...]) -> dict[int, tuple[int, ...]]:
    postings = [dict(Reader.positions(db, "primary", term)) for term in terms]
    lists = sorted((set(values) for values in postings), key=len)
    common = lists[0].intersection(*lists[1:])
    found = {index: phrase_starts([row[index] for row in postings]) for index in common}
    return {index: starts for index, starts in found.items() if starts}


def _phrase(db, terms: tuple[str, ...]) -> set[int]:
    return set(_starts(db, terms))


def _merge(target, extra):
    for ordinal, positions in extra.items():
        target[ordinal] = tuple(sorted(set(target.get(ordinal, ())).union(positions)))


def _matches(db, term: str, forms: bool = True) -> dict[int, tuple[int, ...]]:
    """Find a term as code indexes it, as plain text splits it, and in its simple plural forms."""
    result = _union(db, term)
    parts = prose_parts(term)
    if parts:
        _merge(result, _starts(db, parts))
    if forms:
        for form in word_forms(term):
            _merge(result, _union(db, form))
    return result


def _metadata(db, ordinals):
    result = {}
    ids = sorted(ordinals)
    for offset in range(0, len(ids), 500):
        batch = ids[offset:offset+500]
        placeholders = ",".join("?" for _ in batch)
        for row in db.execute(f"SELECT * FROM chunk WHERE ordinal IN ({placeholders})", batch):
            result[row["ordinal"]] = dict(row)
    return result


def _order(hit: Ranked) -> tuple:
    return -hit.score, hit.metadata["did"], hit.metadata["seq"], hit.metadata["chunk_id"]


def rank(readers: list[Reader], query: Query, filters: Filters = Filters(), *, algorithm: str = "bm25",
         budget: int = 100, k1: float = 1.2, b: float = 0.75, deadline: float | None = None) -> list[Ranked]:
    if algorithm not in {"bm25", "tfidf"} or not 1 <= budget <= 100:
        raise ValueError("Invalid rank configuration")
    with ExitStack() as stack:
        databases = [stack.enter_context(reader.open()) for reader in readers]
        totals = [Reader.stats(db) for db in databases]
        count = sum(n for n, _ in totals)
        if not count:
            return []
        average = sum(length for _, length in totals) / count
        exact_words = {token for phrase in query.phrases + query.code_phrases for token in phrase}
        positive = sorted(set(query.terms).union(exact_words))
        all_lists = []
        frequencies = defaultdict(int)
        for db in databases:
            lists = {("term", token): _matches(db, token, token in query.terms) for token in positive}
            lists.update({("exact", token): dict(Reader.positions(db, "exact", token)) for token in query.literals})
            all_lists.append(lists)
            for key, postings in lists.items():
                frequencies[key] += len(postings)
        hits_by_doc = defaultdict(list)
        for reader, db, lists in zip(readers, databases, all_lists, strict=True):
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError("search_timeout")
            candidate_ids = set().union(*(postings.keys() for postings in lists.values()))
            for number, phrase in enumerate(query.phrases):
                allowed = _phrase(db, phrase)
                if query.code_phrases and query.code_phrases[number] != phrase:
                    allowed |= _phrase(db, query.code_phrases[number])
                candidate_ids.intersection_update(allowed)
            for literal in query.literals:
                candidate_ids.intersection_update(lists["exact", literal])
            blocked = set().union(*(_matches(db, token, False).keys() for token in query.excluded))
            blocked_documents = {row["did"] for row in _metadata(db, blocked).values()}
            for ordinal, row in _metadata(db, candidate_ids).items():
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError("search_timeout")
                if row["did"] in blocked_documents or not filters.accepts(row):
                    continue
                score = 0.0
                for key, postings in lists.items():
                    tf = len(postings.get(ordinal, ()))
                    df = frequencies[key]
                    score += (tfidf(tf, df, count) if algorithm == "tfidf"
                              else bm25(tf, df, count, row["length"], average, k1, b))
                hits_by_doc[row["did"]].append(Ranked(reader.manifest["cid"], reader.manifest["gid"], row, score))
        best = []
        for hits in hits_by_doc.values():
            hits.sort(key=_order)
            first = hits[0]
            evidence = [first.metadata]
            for other in hits[1:]:
                # A file name match has no passage of its own, so any body passage can follow it.
                if min(first.metadata["seq"], other.metadata["seq"]) < 0 or other.metadata["end"] <= first.metadata["start"] or other.metadata["start"] >= first.metadata["end"]:
                    evidence.append(other.metadata)
                    break
            best.append(Ranked(first.cid, first.gid, first.metadata, first.score, tuple(evidence)))
        return nsmallest(budget, best, key=_order)
