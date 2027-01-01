import pytest

from findit.search.fusion import fuse


def test_fusion_unique_document_votes():
    hits = fuse(["A","A","B"],["B","C"])
    assert [hit.did for hit in hits] == ["B","A","C"]
    assert hits[0].score == pytest.approx(1/61+1/62)
    assert hits[0].ranks == {"keyword":2,"semantic":1}
    assert hits[1].ranks == {"keyword":1}
