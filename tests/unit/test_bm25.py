import pytest

from findit.search.scoring import bm25, tfidf


def test_phase_one_body_only_hand_oracle():
    average = 8 / 3
    scores = {
        "A": bm25(2, 2, 3, 3, average),
        "B": 2 * bm25(1, 2, 3, 3, average),
        "C": bm25(1, 2, 3, 2, average),
    }
    assert scores == pytest.approx({"A": .624307, "B": .894277, "C": .523548}, abs=1e-6)
    assert sorted(scores, key=lambda key: (-scores[key], key)) == ["B", "A", "C"]
    assert bm25(0, 0, 0, 0, 0) == 0
    assert tfidf(0, 0, 0) == 0
