from findit.ingest.jobs import Jobs
from findit.ingest.recovery import cleanup_terminal_stage
from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog


def test_cancelled_stage_cleanup_does_not_touch_original(tmp_path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Notes", ["txt"])
    original = tmp_path / "source.txt"
    original.write_bytes(b"Original fixture.")
    staging = BlobStage(tmp_path / "staging", 128, 256)
    staging.append("source.txt", "text/plain", [original.read_bytes()])
    jobs = Jobs(catalog, 8)
    job, _ = jobs.admit("local", cid, "cancelled-job-key", staging, "owner", [None], {})
    assert cleanup_terminal_stage(catalog, tmp_path, job) == 0
    assert jobs.cancel("local", job) == "cancelled"
    assert cleanup_terminal_stage(catalog, tmp_path, job) == 1
    assert cleanup_terminal_stage(catalog, tmp_path, job) == 0
    assert not staging.directory.exists()
    assert original.read_bytes() == b"Original fixture."
