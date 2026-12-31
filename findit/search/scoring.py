"""Reference lexical scores and exact phrase position checks."""

from math import log, log1p


def tfidf(tf: int, df: int, count: int) -> float:
    return (1 + log(tf)) * (1 + log((count + 1) / (df + 1))) if tf else 0.0


def bm25(tf: int, df: int, count: int, length: int, average: float, k1: float = 1.2, b: float = 0.75) -> float:
    if not tf or not count or average <= 0:
        return 0.0
    idf = log1p((count - df + 0.5) / (df + 0.5))
    return idf * (tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average)))


def phrase_starts(positions: list[tuple[int, ...]]) -> tuple[int, ...]:
    if not positions or any(not items for items in positions):
        return ()
    starts = positions[0]
    for shift, occurrences in enumerate(positions[1:], 1):
        matched = []
        left = right = 0
        while left < len(starts) and right < len(occurrences):
            target = starts[left] + shift
            candidate = occurrences[right]
            if target == candidate:
                matched.append(starts[left])
                left += 1
                right += 1
            elif target < candidate:
                left += 1
            else:
                right += 1
        starts = tuple(matched)
    return starts
