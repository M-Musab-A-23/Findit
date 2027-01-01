from random import Random

from findit.search.cache import TraceRegistry
from findit.search.suggest import correction, edit_distance
import pytest


def oracle(left, right):
    prev = list(range(len(right) + 1))
    for i, lchar in enumerate(left, 1):
        row = [i]
        for j, rchar in enumerate(right, 1):
            row.append(min(row[-1]+1, prev[j]+1, prev[j-1]+(lchar != rchar)))
        prev = row
    return prev[-1]


def test_banded_distance_matches_full_matrix():
    rng = Random(1729)
    for _ in range(200):
        left = "".join(rng.choices("abcd", k=rng.randrange(12)))
        right = "".join(rng.choices("abcd", k=rng.randrange(12)))
        for limit in (1, 2):
            assert edit_distance(left, right, limit) == min(oracle(left, right), limit + 1)
    assert correction("thermomter", {"thermometer": 30}) == "thermometer"
    assert correction("CACHE_MISS", {"cache_miss": 30}) is None


def test_cursors_scope_and_expire():
    now = [0]
    traces = TraceRegistry(lambda: now[0])
    trace = traces.issue("session", ("phrase",), (("c","g1",0),), ("a","b"))
    cursor = traces.cursor(trace, 1)
    with pytest.raises(PermissionError):
        traces.page(cursor, "foreign", ("phrase",), (("c","g1",0),))
    with pytest.raises(ValueError, match="stale_cursor"):
        traces.page(cursor, "session", ("phrase",), (("c","g2",0),))
    assert traces.page(cursor, "session", ("phrase",), (("c","g1",0),))[2] == 1
    now[0] = 301
    with pytest.raises(LookupError):
        traces.page(cursor, "session", ("phrase",), (("c","g1",0),))
