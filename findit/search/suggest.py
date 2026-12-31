"""Bounded prefix scans and opt-in edit-distance suggestions."""

from collections import Counter
import re

from findit.index.reader import Reader
from findit.search.tokens import normalize_term


def complete(readers: list[Reader], prefix: str, limit: int = 5) -> list[str]:
    prefix = normalize_term(prefix.strip())
    if not 2 <= len(prefix) <= 64 or not 1 <= limit <= 8:
        return []
    frequencies: Counter[str] = Counter()
    for reader in readers:
        with reader.open() as db:
            terms = db.execute(
                "SELECT token,df FROM term WHERE field='primary' AND token>=? ORDER BY token LIMIT 512", (prefix,),
            )
            for term, df in terms:
                if not term.startswith(prefix):
                    break
                frequencies[term] += df
    return sorted(frequencies, key=lambda term: (-frequencies[term], term))[:limit]


def edit_distance(left: str, right: str, threshold: int) -> int:
    if abs(len(left) - len(right)) > threshold:
        return threshold + 1
    outside = threshold + 1
    previous = {j: j for j in range(min(len(right), threshold) + 1)}
    for i, char in enumerate(left, 1):
        current = {0: i} if i <= threshold else {}
        for j in range(max(1, i-threshold), min(len(right), i+threshold)+1):
            current[j] = min(
                previous.get(j, outside) + 1,
                current.get(j-1, outside) + 1,
                previous.get(j-1, outside) + (char != right[j-1]),
            )
        previous = current
    return min(previous.get(len(right), outside), outside)


def correction(word: str, frequencies: dict[str, int]) -> str | None:
    if not re.fullmatch(r"[^\W\d_]{5,32}", word) or word != word.lower() or word in frequencies:
        return None
    threshold = 1 if len(word) < 8 else 2
    candidates = [
        (edit_distance(word, term, threshold), -frequencies[term], term)
        for term in sorted(frequencies)
        if term.startswith(word[0]) and abs(len(term)-len(word)) <= threshold
    ][:256]
    winners = [item for item in sorted(candidates) if item[0] <= threshold]
    if not winners or len(winners) > 1 and winners[0][:2] == winners[1][:2]:
        return None
    return winners[0][2]
