from hashlib import sha256

from findit.index.reader import Reader
from findit.index.writer import IndexInput, build_index
from findit.search.suggest import complete


def test_prefix_count_then_utf8_order(tmp_path):
    target = tmp_path / "generation"
    texts = ("shade shaded shadow", "shaded sun sunshine")
    inputs = [
        IndexInput(str(i),1,0,str(i),text,str(i),str(i),"txt",None,"und",0,len(text),{})
        for i,text in enumerate(texts)
    ]
    build_index(target,cid="c",gid="g",parent=None,inputs=inputs,config_hash=sha256(b"test").hexdigest())
    assert complete([Reader(target)],"SHA",3) == ["shaded","shade","shadow"]
    assert complete([Reader(target)],"s") == []
