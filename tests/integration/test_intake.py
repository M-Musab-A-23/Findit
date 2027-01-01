from contextlib import nullcontext
from dataclasses import replace
import json
import os

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.config import load_settings
from findit.ingest.intake import Intake
from findit.ingest.jobs import Jobs
from findit.ingest.parsers import Block
from findit.ingest.sandbox import SandboxedParser
from findit.security.session import Sessions
from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog


class FixedParser:
    def parse(self, extension, media, payload, *, cancelled):
        assert extension == "txt" and media == "text/plain" and not cancelled()
        return [Block(payload.decode(), "paragraph", {"line_start": 1, "line_end": 1})], []


def build_intake(tmp_path, parser):
    settings = replace(load_settings(), runtime=tmp_path)
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    collection_id = catalog.create_collection("local", "Private notes", ["txt"])
    catalog.create_collection("other", "Other account", ["txt"])
    staging = BlobStage(tmp_path / "staging", 128, 256)
    staging.append("approved.txt", "text/plain", [b"Known text source."])
    jobs = Jobs(catalog, 8)
    job, _ = jobs.admit("local", collection_id, "test-intake-key-1", staging, "owner", [None], {})
    assert jobs.claim() == job
    return settings, catalog, jobs, job, collection_id, Intake(settings, jobs, parser)


def test_preparation_keeps_revisions_out_of_search_and_jobs_hide_storage_keys(tmp_path):
    settings, catalog, _, job, cid, intake = build_intake(tmp_path, FixedParser())
    staged, = intake.prepare(job)
    assert staged.version == 1
    assert intake.prepare(job) == []
    with catalog.read() as conn:
        assert conn.execute("SELECT current_version FROM document WHERE did=?", (staged.did,)).fetchone()[0] is None
        row = conn.execute("SELECT phase,counts FROM job WHERE job_id=?", (job,)).fetchone()
        assert row["phase"] == "lexical"
        assert json.loads(row["counts"])["pending"] == 1
    sessions = Sessions()
    app = create_app(settings, catalog=catalog, sessions=sessions, lease=lambda path: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        assert client.get("/api/v1/collections").status_code == 401
        response = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()},
                               headers={"Origin": settings.origin})
        assert response.status_code == 200
        listed = client.get("/api/v1/collections").json()["items"]
        assert [item["cid"] for item in listed] == [cid]
        assert client.get(f"/api/v1/collections/{cid}").json()["docs"] == 0
        status = client.get(f"/api/v1/jobs/{job}").json()
        assert status["items"][0] == {"item_no": 1, "outcome": "pending", "safe_code": None, "did": staged.did,
                                      "name": "approved.txt"}
        with catalog.read() as conn:
            handle = json.loads(conn.execute("SELECT source_handle FROM job_item").fetchone()[0])
        assert handle["stage"] not in json.dumps(status) and handle["key"] not in json.dumps(status)


@pytest.mark.skipif(os.environ.get("FINDIT_TEST_WSL") != "1", reason="Requires approved Ubuntu WSL worker")
def test_intake_uses_real_sandbox(tmp_path):
    _, catalog, _, job, _, intake = build_intake(tmp_path, SandboxedParser())
    staged, = intake.prepare(job)
    with catalog.read() as conn:
        text = conn.execute("SELECT display FROM block WHERE did=?", (staged.did,)).fetchone()[0]
    assert text == "Known text source."
