from dataclasses import replace
from hashlib import sha256

import pytest

from findit.models.fixture import FixtureEmbedder
from findit.search.vector import VectorReader, normalize, write_vectors


def test_exact_mask_persistence_and_open_checks(tmp_path):
    model = FixtureEmbedder()
    description = model.describe()
    entries = [(key,sha256(key.encode()).hexdigest(),value)
               for key,value in zip("ABC",model.encode("document",list("ABC")),strict=True)]
    write_vectors(tmp_path,"c1","g1",description,entries,fixture=True)
    reader = VectorReader(tmp_path,"c1","g1",description,fixture=True)
    values = reader.query(model.encode("query",["q"])[0],set("ABC"),3)
    assert [item[0] for item in values] == ["A","B","C"]
    assert [item[1] for item in values] == pytest.approx([1,.6,0])
    assert [x[0] for x in reader.query([1,0,0],{"B","C"},3)] == ["B","C"]
    with pytest.raises(ValueError,match="model_mismatch"):
        VectorReader(tmp_path,"c2","g1",description,fixture=True)
    with pytest.raises(ValueError,match="model_mismatch"):
        VectorReader(tmp_path,"c1","g1",replace(description,dimension=4),fixture=True)
    with pytest.raises(ValueError,match="model_mismatch"):
        VectorReader(tmp_path,"c1","g1",description)


@pytest.mark.parametrize("data",[(0,0,0),(1,2),(1,float("nan"),2),(1,float("inf"),2)])
def test_reject_bad_vectors(data):
    with pytest.raises(ValueError,match="invalid_vector"):
        normalize(data,3)
