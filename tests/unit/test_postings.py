from hashlib import sha256
import json
from pathlib import Path

import pytest

from findit.index.reader import Reader
from findit.index.writer import IndexInput, build_index


def terms():
    for did, text in (("A", "red fox fox"), ("B", "fox red den"), ("C", "red den")):
        yield IndexInput(did, 1, 0, did, text, did, did, "txt", None, "und", 0, len(text), {})


def test_sorted_positional_artifact_and_reopen(tmp_path: Path):
    directories = [tmp_path / "g1", tmp_path / "g2"]
    config = sha256(b"test").hexdigest()
    first, second = [
        build_index(folder, cid="c1", gid=folder.name, parent=None, inputs=terms(), config_hash=config,
                    spill_bytes=64 if folder.name == "g1" else 1024)
        for folder in directories
    ]
    assert first["build_key"] == second["build_key"]
    assert first["stats"] == {"docs": 3, "chunks": 3, "tokens": 8}
    reader = Reader(directories[0])
    with reader.open() as db:
        assert reader.stats(db) == (3, 8)
        assert list(reader.positions(db, "primary", "fox")) == [(1, (1, 2)), (2, (0,))]
        assert [tuple(r) for r in db.execute("SELECT token,df,cf FROM term ORDER BY term_id")] == [
            ("den", 2, 2), ("fox", 2, 3), ("red", 3, 3),
        ]
    with reader.path.open("ab") as broken:
        broken.write(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        Reader(directories[0])
