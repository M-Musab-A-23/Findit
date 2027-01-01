"""File names, replacements, duplicates, lists and filters on uploaded documents."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.security.session import Sessions

from test_ingest_resilience import Service


class Library(Service):
    def __init__(self, root):
        super().__init__(root)
        self.sessions = Sessions()
        self.app = create_app(self.settings, catalog=self.catalog, generations=self.generations, jobs=self.jobs,
                              sessions=self.sessions, lease=lambda _: nullcontext())

    def connect(self, client):
        self.client = client
        origin = {"Origin": self.settings.origin}
        grant = client.post("/api/v1/session", json={"ticket": self.sessions.issue_ticket()}, headers=origin).json()
        client.headers.update(origin | {"X-CSRF-Token": grant["csrf"]})

    def add(self, cid, *files):
        job = self.admit(cid, *files)
        self.run_next()
        return self.client.get(f"/api/v1/jobs/{job}").json()

    def search(self, cid, query, **filters):
        reply = self.client.post("/api/v1/search", json={"query": query, "collection_ids": [cid], "filters": filters})
        return reply.json()["items"] if reply.status_code == 200 else reply.json()["error"]

    def titles(self, cid, query, **filters):
        return [hit["title"] for hit in self.search(cid, query, **filters)]


@pytest.fixture
def library(tmp_path):
    service = Library(tmp_path)
    with TestClient(service.app, base_url=service.settings.origin) as client:
        service.connect(client)
        yield service


def test_file_names_are_searchable_and_open_a_real_passage(library):
    cid = library.collection()
    library.add(cid, ("budget-2026.txt", "Totals for the year."), ("other.txt", "Unrelated words."))
    for query in ("budget", "budget-2026.txt", "Budget-2026"):
        assert library.titles(cid, query)[0] == "budget-2026.txt"
    hit = library.search(cid, "budget")[0]
    assert hit["snippet"] == "Totals for the year." and hit["why"] == ["file_name"]
    gid = library.active(cid)
    preview = library.client.get(f"/api/v1/chunks/{hit['chunk_id']}?gid={gid}&version={hit['version']}")
    assert preview.status_code == 200 and preview.json()["display"] == "Totals for the year."


def test_same_name_replaces_the_old_version(library):
    cid = library.collection()
    library.add(cid, ("plan.txt", "budget is 100 dollars"))
    replaced = library.add(cid, ("PLAN.txt", "budget is 250 dollars"))
    assert [item["outcome"] for item in replaced["items"]] == ["updated"]
    hits = library.search(cid, "budget dollars")
    assert [(hit["version"], hit["snippet"]) for hit in hits] == [(2, "budget is 250 dollars")]
    assert [item["outcome"] for item in library.add(cid, ("PLAN.txt", "budget is 250 dollars"))["items"]] == ["duplicate"]
    library.add(cid, ("more.txt", "another file"))
    with library.catalog.read() as conn:
        assert conn.execute("SELECT count(*) FROM revision WHERE version=1 AND title='plan.txt'").fetchone()[0] == 0
    blobs = [path for path in (library.settings.runtime / "blobs").rglob("*") if path.is_file()]
    assert len(blobs) == 2


def test_two_files_with_one_name_in_a_batch_are_both_kept(library):
    cid = library.collection()
    result = library.add(cid, ("notes.txt", "first apple"), ("notes.txt", "second pear"))
    assert [item["outcome"] for item in result["items"]] == ["added", "added"]
    assert len(library.search(cid, "apple")) == len(library.search(cid, "pear")) == 1


def test_deleted_name_starts_again(library):
    cid = library.collection()
    library.add(cid, ("plan.txt", "old text"), ("keep.txt", "kept"))
    document = next(item for item in documents(library, cid) if item["title"] == "plan.txt")
    reply = library.client.delete(f"/api/v1/documents/{document['did']}", headers={
        "If-Match": f'"{document["version"]}"', "Idempotency-Key": uuid4().hex})
    assert reply.status_code == 202
    library.run_next()
    assert [item["outcome"] for item in library.add(cid, ("plan.txt", "old text"))["items"]] == ["added"]


def test_duplicates_are_reported_the_same_way_every_time(library):
    cid = library.collection()
    outcomes = [library.add(cid, (f"copy{number}.txt", "identical text"))["items"][0]["outcome"] for number in range(8)]
    assert outcomes == ["added"] + ["duplicate"] * 7
    assert library.titles(cid, "identical") == ["copy0.txt"]
    listed = {item["title"]: item["duplicate_of"] for item in documents(library, cid)}
    assert listed["copy0.txt"] is None and listed["copy5.txt"] == "copy0.txt"


def documents(library, cid, limit=50):
    items, cursor = [], None
    while True:
        params = {"limit": limit} | ({"cursor": cursor} if cursor else {})
        page = library.client.get(f"/api/v1/collections/{cid}/documents", params=params).json()
        items += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return items


def test_every_list_pages_without_gaps(library):
    cid = library.collection("A first")
    names = [f"File {number:02}.txt" for number in range(7)] + ["file 03b.txt"]
    library.add(cid, *((name, f"text {name}") for name in names))
    assert [item["title"] for item in documents(library, cid, 3)] == sorted(names, key=str.casefold)
    for number in range(23):
        library.collection(f"Shelf {number:02}")
    for path, key, total in (("collections", "cid", 24), ("jobs", "job_id", 1)):
        seen, cursor = [], None
        while True:
            page = library.client.get(f"/api/v1/{path}", params={"limit": 10} | ({"cursor": cursor} if cursor else {})).json()
            seen += [item[key] for item in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert len(seen) == len(set(seen)) == total


def test_foreign_cursors_are_rejected(library):
    cid = library.collection("A")
    library.collection("B")
    cursor = library.client.get("/api/v1/collections", params={"limit": 1}).json()["next_cursor"]
    for path in (f"collections/{cid}/documents", "jobs"):
        assert library.client.get(f"/api/v1/{path}", params={"cursor": cursor}).status_code == 422
    assert library.client.get("/api/v1/collections", params={"cursor": "%%%"}).status_code == 422
    assert library.client.get(f"/api/v1/collections/{uuid4()}/documents").status_code == 404


def test_suggestions_and_filters_for_uploads(library):
    cid = library.collection()
    library.add(cid, ("Field Report.txt", "rainfall in spring"))
    reply = library.client.post("/api/v1/autocomplete", json={"collection_ids": [cid], "prefix": "rain"})
    assert [item["text"] for item in reply.json()["items"]] == ["rainfall"]
    assert library.titles(cid, "rainfall", sources=["report"]) == ["Field Report.txt"]
    assert library.titles(cid, "rainfall", sources=["invoice"]) == []
    now = datetime.now(timezone(timedelta(hours=5)))
    assert library.titles(cid, "rainfall", added_from=(now - timedelta(hours=1)).isoformat()) == ["Field Report.txt"]
    assert library.titles(cid, "rainfall", added_from=(now + timedelta(hours=1)).isoformat()) == []


def test_query_problems_are_explained(library):
    cid = library.collection()
    library.add(cid, ("a.txt", "5 inch pipe in D Projects"))
    assert library.titles(cid, '5" pipe') == ["a.txt"]
    assert library.titles(cid, "D:\\Projects") == ["a.txt"]
    assert "only excluded words" in library.search(cid, "-pipe")["message"]
    assert "at least one word" in library.search(cid, "???")["message"]


def test_job_file_names_disappear_with_their_documents(library):
    cid = library.collection()
    job = library.add(cid, ("private plan.txt", "text"))
    assert job["items"][0]["name"] == "private plan.txt"
    with library.catalog.write() as conn:
        conn.execute("UPDATE collection SET state='deleting' WHERE cid=?", (cid,))
    assert library.client.get(f"/api/v1/jobs/{job['job_id']}").json()["items"][0]["name"] is None


def test_catalog_stays_small(library):
    cid = library.collection()
    text = "\n\n".join(f"The quick report number {n} covers rainfall and soil in the northern valley during spring."
                       for n in range(2700))
    library.add(cid, ("report.txt", text))
    with library.catalog.write() as conn:
        pages, size = conn.execute("PRAGMA page_count").fetchone()[0], conn.execute("PRAGMA page_size").fetchone()[0]
    assert pages * size < 8 * len(text)
