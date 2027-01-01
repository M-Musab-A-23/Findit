from math import log2

import pytest

from findit.eval.metrics import evaluate, percentile


def test_e1_metric_hand_oracle():
    scores=evaluate(["B","A"],{"A":2,"B":1},5)
    assert scores["precision"]==.4
    assert scores["recall"]==1
    assert scores["rr"]==1
    assert scores["ndcg"]==pytest.approx((1+3/log2(3))/(3+1/log2(3)))
    none=evaluate([],{},10)
    assert none["ndcg"] is None and none["no_hit"]
    assert percentile([1,5,2,3],95)==5
