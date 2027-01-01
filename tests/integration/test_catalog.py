from pathlib import Path
import sqlite3

import pytest

from findit.store.catalog import Catalog, canonical, document_id, stamp


def test_owner_scope_and_stable_source_identity(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    catalog.initialize()
    cid = catalog.create_collection("reader", " Field notes ", ["txt", "md", "txt"])
    assert catalog.list_collections("other") == []
    entry, = catalog.list_collections("reader")
    assert (entry["cid"], entry["name"], entry["allowed_types"]) == (cid, "Field notes", ["md", "txt"])
    assert document_id(cid, "source") == document_id(cid, "source")
    assert document_id(cid, "source") != document_id("other", "source")
    with pytest.raises(sqlite3.IntegrityError), catalog.write() as conn:
        conn.execute("INSERT INTO document(did,cid,sid,status) VALUES ('doc',?,'missing','staged')", (cid,))


def test_backup_integrity_and_revocation_gate(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("reader", "Archives", ["txt"])
    backup = tmp_path / "snapshot.sqlite3"
    catalog.backup(backup)
    catalog.validate_restore(backup)
    with pytest.raises(FileExistsError):
        catalog.backup(backup)
    with catalog.write() as conn:
        conn.execute("UPDATE collection SET epoch=1 WHERE cid=?", (cid,))
        conn.execute("INSERT INTO revocation VALUES (?,1,'d1',1,'delete','pending',?)", (cid, stamp()))
    with pytest.raises(ValueError, match="lose current revocations"):
        catalog.validate_restore(backup)
    latest = tmp_path / "new.sqlite3"
    catalog.backup(latest)
    catalog.validate_restore(latest)


def test_newer_schema_is_rejected(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    with catalog.write() as conn:
        conn.execute("PRAGMA user_version = 2")
    with pytest.raises(RuntimeError, match="Unsupported catalog schema"):
        catalog.initialize()
