import json
from pathlib import Path

import pytest

from findit.ingest.stage import stage_fixture
from findit.store.catalog import Catalog


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "e1"


def test_full_fixture_staging_preserves_originals_and_read_boundaries(tmp_path):
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    ids = {split: catalog.create_collection("owner", split, ["txt", "md", "csv", "html", "pdf", "docx"])
           for split in ("dev", "test")}
    records = [json.loads(line) for line in (FIXTURES / "corpus.jsonl").read_bytes().splitlines()]
    representatives = set()
    staged_ids = {}
    for record in records:
        label, split, extension = record["id"], record["split"], record["format"]
        file = FIXTURES / "inputs" / split / f"{label}.{extension}"
        original = file.read_bytes()
        item = stage_fixture(catalog, tmp_path, "owner", ids[split], label, extension, original)
        assert file.read_bytes() == original
        representatives.add((split, item.content_hash))
        staged_ids[label] = item.did
    assert len(representatives) == 22
    with catalog.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM document WHERE current_version IS NULL").fetchone()[0] == 24
        assert connection.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 0
    same = stage_fixture(catalog, tmp_path, "owner", ids["dev"], "D10", "txt", b"Moss.")
    updated = stage_fixture(catalog, tmp_path, "owner", ids["dev"], "D10", "txt", b"Moss grows in shade.")
    assert same.did == updated.did == staged_ids["D10"]
    assert same.version == 1 and updated.version == 2
    with pytest.raises(LookupError, match="collection_unavailable"):
        stage_fixture(catalog, tmp_path, "other", ids["dev"], "D10", "txt", b"Moss.")
