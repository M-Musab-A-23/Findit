"""One bad input, a failed write or an interruption must not block other work."""

from contextlib import nullcontext
from dataclasses import replace
import json
import sqlite3
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.config import load_settings
from findit.index.generations import Generations
from findit.ingest.coordinator import Coordinator
from findit.ingest.jobs import Jobs
from findit.ingest.parsers import ParseError
from findit.ingest.worker import parse_sandboxed
from findit.security.session import Sessions
from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog


class DirectParser:
    """Run the real parsers in process. Isolation has its own WSL tests."""

    delay = 0.0

    def parse(self, extension, media, payload, *, cancelled=lambda: False):
        deadline = time.monotonic() + self.delay
        while time.monotonic() < deadline:
            if cancelled():
                raise ParseError("cancelled")
            time.sleep(0.02)
        return parse_sandboxed(extension, media, payload)


class Service:
    def __init__(self, root):
        self.settings = replace(load_settings(), runtime=root)
        self.catalog = Catalog(root / "catalog.sqlite3")
        self.catalog.initialize()
        self.generations = Generations(self.catalog, self.settings)
        self.jobs = Jobs(self.catalog, 8)
        self.coordinator = Coordinator(self.generations, self.jobs)
        self.parser = self.coordinator.intake.parser = DirectParser()

    def collection(self, name="Notes"):
        return self.catalog.create_collection("local", name, ["txt", "md"])

    def admit(self, cid, *files):
        stage = BlobStage(self.settings.runtime / "staging", 10 * 2**20, 40 * 2**20)
        for name, body in files:
            media = "text/markdown" if name.endswith(".md") else "text/plain"
            stage.append(name, media, [body.encode()])
        job, _ = self.jobs.admit("local", cid, uuid4().hex, stage, "owner", [None] * len(files), {})
        return job

    def enqueue(self, cid, kind, gid):
        job = str(uuid4())
        with self.catalog.write() as conn:
            conn.execute(
                "INSERT INTO job(job_id,cid,kind,session_owner,idempotency_key,input_digest,state,phase,limits,counts,"
                "created_at,base_gid) VALUES(?,?,?,'local',?,'x','queued','lexical','{}','{}','9999',?)",
                (job, cid, kind, uuid4().hex, gid),
            )
        return job

    def run_next(self):
        job = self.jobs.claim()
        self.coordinator._execute(job)
        return job

    def job(self, job_id):
        with self.catalog.read() as conn:
            row = dict(conn.execute("SELECT * FROM job WHERE job_id=?", (job_id,)).fetchone())
            row["items"] = [tuple(item) for item in conn.execute(
                "SELECT status,safe_code FROM job_item WHERE job_id=? ORDER BY item_no", (job_id,))]
        return row

    def active(self, cid):
        with self.catalog.read() as conn:
            return conn.execute("SELECT active_gid FROM collection WHERE cid=?", (cid,)).fetchone()[0]

    def wait(self, job_id, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            row = self.job(job_id)
            if row["state"] not in {"queued", "running"}:
                return row
            time.sleep(0.05)
        pytest.fail(f"Job stayed {row['state']}")

    def staged_files(self):
        return [path for path in (self.settings.runtime / "staging").rglob("*") if path.is_file()]

    def wait_for_cleanup(self, seconds=10):
        """Private copies are deleted just after a job is marked as finished."""
        deadline = time.monotonic() + seconds
        while self.staged_files() and time.monotonic() < deadline:
            time.sleep(0.05)
        return self.staged_files()


@pytest.fixture
def service(tmp_path):
    instance = Service(tmp_path)
    yield instance
    if instance.coordinator.worker is not None:
        instance.coordinator.close()


def test_long_document_is_indexed_with_its_batch(service):
    cid = service.collection()
    outline = "\n".join(f"# Heading {number}\nBody {number}" for number in range(1500))
    job = service.admit(cid, ("small.txt", "good apple"), ("outline.md", outline))
    service.run_next()
    assert service.job(job)["items"] == [("added", None), ("added", None)]


def test_section_limit_fails_only_that_file(service, monkeypatch):
    monkeypatch.setattr("findit.ingest.chunk.MAX_CHUNKS", 5, raising=False)
    cid = service.collection()
    outline = "\n".join(f"# Heading {number}\nBody {number}" for number in range(1100))
    job = service.admit(cid, ("small.txt", "good apple"), ("outline.md", outline))
    service.run_next()
    row = service.job(job)
    assert row["state"] == "partial"
    assert row["items"] == [("added", None), ("failed", "document_too_long")]
    blobs = [path for path in (service.settings.runtime / "blobs").rglob("*") if path.is_file()]
    assert len(blobs) == 1


def test_unexpected_file_error_fails_only_that_file(service):
    cid = service.collection()
    original = service.parser.parse

    def parse(extension, media, payload, **options):
        if payload == b"broken":
            raise ValueError("unexpected detail that must stay private")
        return original(extension, media, payload, **options)

    service.parser.parse = parse
    job = service.admit(cid, ("bad.txt", "broken"), ("good.txt", "good apple"))
    service.run_next()
    assert service.job(job)["items"] == [("failed", "file_unreadable"), ("added", None)]


def test_failed_error_write_does_not_block_the_queue(service, monkeypatch):
    cid = service.collection()
    rebuild, terminate = service.generations.rebuild, service.jobs._terminate
    failures = {"rebuild": 1, "terminate": 1}

    def broken_rebuild(*args, **options):
        if failures["rebuild"]:
            failures["rebuild"] -= 1
            raise OSError("disk full")
        return rebuild(*args, **options)

    def broken_terminate(*args):
        if failures["terminate"]:
            failures["terminate"] -= 1
            raise sqlite3.OperationalError("database is locked")
        return terminate(*args)

    monkeypatch.setattr(service.generations, "rebuild", broken_rebuild)
    monkeypatch.setattr(service.jobs, "_terminate", broken_terminate)
    stuck = service.admit(cid, ("first.txt", "first file"))
    later = service.admit(cid, ("second.txt", "second file"))
    service.coordinator.start()
    assert service.wait(stuck)["state"] == "failed"
    assert service.wait(later)["state"] == "succeeded"
    assert service.wait_for_cleanup() == []


def test_queued_rebuild_uses_the_index_published_before_it(service):
    cid = service.collection()
    service.admit(cid, ("one.txt", "one"))
    service.run_next()
    previous = service.active(cid)
    service.admit(cid, ("two.txt", "two"))
    rebuild = service.enqueue(cid, "rebuild", previous)
    service.run_next()
    assert service.active(cid) != previous
    assert service.run_next() == rebuild
    assert service.job(rebuild)["state"] == "succeeded"


def test_old_index_versions_are_removed(service):
    cid = service.collection()
    service.admit(cid, ("one.txt", "one apple"))
    service.run_next()
    for _ in range(4):
        job = service.enqueue(cid, "rebuild", service.active(cid))
        service.run_next()
        assert service.job(job)["state"] == "succeeded"
    kept = {path.name for path in (service.settings.runtime / "generations" / cid).iterdir()}
    assert len(kept) == 2 and service.active(cid) in kept


def test_index_version_in_use_is_kept_until_released(service):
    from findit.index.recovery import prune_retired
    cid = service.collection()
    service.admit(cid, ("one.txt", "one apple"))
    service.run_next()
    folder = service.settings.runtime / "generations" / cid
    first = service.active(cid)
    with service.generations.pin("local", (cid,)):
        for _ in range(3):
            service.enqueue(cid, "rebuild", service.active(cid))
            service.run_next()
        assert (folder / first).exists()
    prune_retired(service.generations)
    assert not (folder / first).exists()


def test_startup_removes_abandoned_private_copies(service):
    cid = service.collection()
    interrupted = service.admit(cid, ("one.txt", "private one"))
    assert service.jobs.claim() == interrupted
    orphan = BlobStage(service.settings.runtime / "staging", 100, 100)
    orphan.append("two.txt", "text/plain", [b"private two"])
    waiting = service.admit(cid, ("three.txt", "still queued"))
    service.coordinator.start()
    assert service.wait(interrupted)["state"] == "failed"
    assert service.wait(waiting)["state"] == "succeeded"
    deadline = time.monotonic() + 3
    while service.staged_files() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert service.staged_files() == []


def test_shutdown_stops_an_active_parse(service):
    service.parser.delay = 20
    job = service.admit(service.collection(), ("slow.txt", "slow"))
    service.coordinator.start()
    while service.job(job)["state"] != "running":
        time.sleep(0.02)
    started = time.monotonic()
    service.coordinator.close()
    assert time.monotonic() - started < 3
    assert service.job(job)["state"] == "cancelled"


def test_locked_catalog_is_retryable_and_keeps_the_server_responsive(service):
    from threading import Thread
    sessions = Sessions()
    settings = service.settings
    app = create_app(settings, catalog=service.catalog, generations=service.generations, jobs=service.jobs,
                     sessions=sessions, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        grant = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()},
                            headers={"Origin": settings.origin}).json()
        headers = {"Origin": settings.origin, "X-CSRF-Token": grant["csrf"], "Idempotency-Key": uuid4().hex}
        blocker = sqlite3.connect(service.catalog.path, isolation_level=None)
        blocker.execute("BEGIN IMMEDIATE")
        replies = []
        try:
            writer = Thread(target=lambda: replies.append(client.post(
                "/api/v1/collections", headers=headers,
                json={"name": "Later", "visibility": "private", "allowed_types": ["txt"]})))
            writer.start()
            time.sleep(0.2)
            started = time.monotonic()
            assert client.get("/api/v1/health/live").status_code == 200
            assert time.monotonic() - started < 1
            writer.join()
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()
        reply, = replies
        assert reply.status_code == 503, reply.text
        assert reply.json()["error"]["code"] == "catalog_busy" and reply.json()["error"]["retryable"]
        assert reply.headers["retry-after"] == "1"
        assert client.post("/api/v1/collections", headers=headers, json={
            "name": "Later", "visibility": "private", "allowed_types": ["txt"]}).status_code == 201
