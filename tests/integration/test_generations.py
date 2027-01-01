from dataclasses import replace

import pytest

from findit.config import load_settings
from findit.index.generations import Generations
from findit.ingest.stage import stage_fixture
from findit.search.lexical import rank
from findit.search.parse import parse_query
from findit.store.catalog import Catalog


def test_generation_cas_reopen_and_interrupted_publish(tmp_path):
    settings = replace(load_settings(), runtime=tmp_path)
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Fixture search", ["txt"])
    a = stage_fixture(catalog, tmp_path, "local", cid, "A", "txt", b"red fox fox")
    stage_fixture(catalog, tmp_path, "local", cid, "B", "txt", b"fox red den")
    stage_fixture(catalog, tmp_path, "local", cid, "C", "txt", b"red den")
    service = Generations(catalog, settings)
    first = service.rebuild("local", cid, fixtures=True)
    with service.pin("local", (cid,)) as snapshot:
        assert snapshot == ((cid, first, 0),)
        assert service.leases.referenced(cid, first)
        hit, = rank([service.reader(cid, first)], parse_query('"red fox"'))
        assert hit.metadata["did"] == a.did
        stage_fixture(catalog, tmp_path, "local", cid, "A", "txt", b"gray fox fox")
        def fail():
            raise RuntimeError("process interrupted")
        with pytest.raises(RuntimeError, match="process interrupted"):
            service.rebuild("local", cid, fixtures=True, after_rename=fail)
        assert service.snapshot("local", (cid,)) == snapshot
        assert len(rank([service.reader(cid, first)], parse_query('"red fox"'))) == 1
    second = service.rebuild("local", cid, fixtures=True)
    reopened = Generations(catalog, settings)
    assert reopened.snapshot("local", (cid,)) == ((cid, second, 0),)
    assert rank([reopened.reader(cid, second)], parse_query('"red fox"')) == []
    assert len(rank([reopened.reader(cid, second)], parse_query('"gray fox"'))) == 1
    with pytest.raises(LookupError):
        reopened.snapshot("other", (cid,))
