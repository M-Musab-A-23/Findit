from findit.ingest.stage import stage_fixture
from findit.store.catalog import Catalog, stamp
from findit.store.purge import purge_unpublished


def test_purge_retains_shared_blobs_until_final_reference(tmp_path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Notes", ["txt"])
    payload = b"Identical synthetic text"
    one = stage_fixture(catalog, tmp_path, "local", cid, "ONE", "txt", payload)
    two = stage_fixture(catalog, tmp_path, "local", cid, "TWO", "txt", payload)
    paths = list((tmp_path / "blobs" / cid).iterdir())
    assert len(paths) == 1
    for epoch, revision in enumerate((one, two), 1):
        with catalog.write() as conn:
            conn.execute("UPDATE collection SET epoch=? WHERE cid=?", (epoch, cid))
            conn.execute("INSERT INTO revocation VALUES (?,?,?,?,?, 'pending',?)",
                         (cid, epoch, revision.did, revision.version, "test", stamp()))
        assert purge_unpublished(catalog, tmp_path, cid, revision.did) == (epoch - 1)
        assert paths[0].exists() == (epoch == 1)
        with catalog.read() as conn:
            assert not conn.execute("SELECT 1 FROM revision WHERE did=?", (revision.did,)).fetchone()
            assert conn.execute("SELECT purge_status FROM revocation WHERE did=?", (revision.did,)).fetchone()[0] == "purged"
