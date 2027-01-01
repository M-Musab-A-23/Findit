from contextlib import closing
import json
from pathlib import Path

import pytest

from findit.ingest.jobs import JobError, Jobs
from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog


@pytest.fixture
def intake(tmp_path: Path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("owner", "Notes", ["txt"])
    stage = BlobStage(tmp_path / "stage", 12, 20)
    stage.append("note.txt", "text/plain", [b"hello"])
    now = [0.0]
    return catalog, cid, stage, Jobs(catalog, 2, lambda: now[0]), now


def test_admission_replay_cancel_and_restart(intake):
    catalog, cid, stage, jobs, now = intake
    key = "synthetic-key-000"
    job, created = jobs.admit("owner", cid, key, stage, "owner", [None], {})
    assert created
    assert jobs.admit("owner", cid, key, stage, "owner", [None], {}) == (job, False)
    with pytest.raises(JobError, match="idempotency_conflict"):
        jobs.admit("owner", cid, key, stage, "permission", [None], {})
    with pytest.raises(JobError, match="not_found"):
        jobs.admit("other", cid, key, stage, "owner", [None], {})
    assert jobs.claim() == job
    assert jobs.claim() is None
    assert jobs.refresh(job)
    assert jobs.cancel("owner", job) == "cancelling"
    assert not jobs.refresh(job)
    now[0] = 61.0
    assert jobs.recover_abandoned() == 1
    with catalog.read() as conn:
        row = conn.execute("SELECT * FROM job WHERE job_id=?", (job,)).fetchone()
        assert row["state"] == "cancelled"
        assert json.loads(row["counts"])["cancelled"] == 1


@pytest.mark.parametrize("name", ["../other.txt", "CON.txt", "report.txt:alternate", "bad.txt "])
def test_unsafe_labels_are_rejected(intake, name):
    _, _, stage, _, _ = intake
    with pytest.raises(ValueError, match="invalid_filename"):
        stage.append(name, "text/plain", [b"body"])


def test_stream_limits_leave_no_partial_file(intake):
    _, _, stage, _, _ = intake
    with pytest.raises(ValueError, match="upload_limit"):
        stage.append("second.txt", "text/plain", [b"x" * 10, b"x" * 3])
    assert len(list(stage.directory.iterdir())) == 1
    stage.discard()
    assert not stage.directory.exists()
