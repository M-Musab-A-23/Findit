import json
from pathlib import Path
import subprocess
import sys

import pytest

from findit.ingest.jobs import Jobs
from findit.ingest.stage import stage_fixture
from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog, stamp


def test_process_exit_rolls_back_uncommitted_sqlite_mutation(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Before interruption", ["txt"])
    child = subprocess.run([
        sys.executable, "-B", "-c",
        "import os,sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('BEGIN IMMEDIATE'); "
        "c.execute('UPDATE collection SET name=? WHERE cid=?', ('Uncommitted',sys.argv[2])); os._exit(17)",
        str(catalog.path), cid,
    ], capture_output=True, timeout=5, check=False)
    assert child.returncode == 17
    reopened = Catalog(catalog.path)
    reopened.initialize()
    assert reopened.list_collections("local")[0]["name"] == "Before interruption"


def test_abandoned_lease_is_reconciled_once(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Notes", ["txt"])
    stage = BlobStage(tmp_path / "stage", 128, 256)
    stage.append("entry.txt", "text/plain", [b"An entry."])
    jobs = Jobs(catalog, 8, lambda: 0)
    job, _ = jobs.admit("local", cid, "interrupted-job-1", stage, "owner", [None], {})
    assert jobs.claim() == job
    restarted = Jobs(Catalog(catalog.path), 8, lambda: 61)
    assert restarted.recover_abandoned() == 1
    assert restarted.recover_abandoned() == 0
    with catalog.read() as conn:
        row = conn.execute("SELECT state,counts,safe_code FROM job WHERE job_id=?", (job,)).fetchone()
        assert row["state"] == "failed"
        assert row["safe_code"] == "worker_interrupted"
        assert json.loads(row["counts"])["failed"] == 1


def test_revocation_survives_backup_gate_and_blocks_new_revisions(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Notes", ["txt"])
    staged = stage_fixture(catalog, tmp_path, "local", cid, "missing", "txt", b"Private content.")
    backup = tmp_path / "before.sqlite3"
    catalog.backup(backup)
    with catalog.write() as conn:
        conn.execute("UPDATE collection SET epoch=1 WHERE cid=?", (cid,))
        conn.execute("INSERT INTO revocation VALUES(?,1,?,1,'delete','pending',?)", (cid, staged.did, stamp()))
    with pytest.raises(ValueError, match="lose current revocations"):
        catalog.validate_restore(backup)
    with pytest.raises(LookupError, match="source_revoked"):
        stage_fixture(catalog, tmp_path, "local", cid, "missing", "txt", b"New content.")
