from hashlib import sha256
from random import Random

import pytest

from findit.index.reader import Reader
from findit.index.writer import IndexInput, build_index
from findit.search.lexical import Filters, rank
from findit.search.parse import parse_query
from findit.search.scoring import bm25


def build(root, texts):
    inputs = [
        IndexInput(did, 1, 0, did, text, did, did, "txt", None, "und", 0, len(text), {}, code)
        for did, text, code in sorted(texts)
    ]
    build_index(root, cid="c", gid=root.name, parent=None, inputs=inputs, config_hash=sha256(b"test").hexdigest())
    return Reader(root)


def results(reader, text, **kwargs):
    return [hit.metadata["did"] for hit in rank([reader], parse_query(text), **kwargs)]


def test_query_constraints(tmp_path):
    reader = build(tmp_path / "generation", [
        ("A", "red fox fox", False), ("B", "fox red den", False), ("C", "red den", False),
        ("D", "CACHE_MISS error", True),
    ])
    assert results(reader, '"red fox"') == ["A"]
    assert results(reader, '"fox red"') == ["B"]
    assert results(reader, "fox -den") == ["A"]
    assert results(reader, "`CACHE_MISS`") == ["D"]
    assert results(reader, "`cache_miss`") == []
    assert results(reader, "miss") == ["D"]
    assert results(reader, 'fox', filters=Filters(formats=("pdf",))) == []
    assert results(reader, 'fox', filters=Filters(sources=("B",))) == ["B"]
    assert results(reader, 'fox', filters=Filters(from_date="2026-01-01")) == []
    assert results(reader, "unknown") == []


@pytest.mark.parametrize("query", ["-only", "!!!", '-"two words" fox', "x " * 33])
def test_invalid_grammar(query):
    with pytest.raises(ValueError):
        parse_query(query)


def test_heap_order_matches_exhaustive_bm25(tmp_path):
    rng = Random(1729)
    words = ["one", "two", "three", "four", "five"]
    corpus = [(f"{number:02d}", rng.choices(words, k=rng.randrange(2, 10))) for number in range(25)]
    reader = build(tmp_path / "generation", [(did, " ".join(tokens), False) for did, tokens in corpus])
    average = sum(len(tokens) for _, tokens in corpus) / len(corpus)
    for _ in range(100):
        query = set(rng.sample(words, rng.randrange(1, len(words))))
        dfs = {word: sum(word in tokens for _, tokens in corpus) for word in query}
        scored = [(did, sum(bm25(tokens.count(word), dfs[word], len(corpus), len(tokens), average) for word in sorted(query)))
                  for did, tokens in corpus if query.intersection(tokens)]
        expected = sorted(scored, key=lambda item: (-item[1], item[0]))[:5]
        assert results(reader, " ".join(sorted(query)), budget=5) == [did for did, _ in expected]
