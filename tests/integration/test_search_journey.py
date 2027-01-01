from contextlib import nullcontext
from dataclasses import replace
import json
import os
import time

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.config import load_settings
from findit.index.generations import Generations
from findit.ingest.coordinator import Coordinator
from findit.ingest.jobs import Jobs
from findit.ingest.stage import stage_fixture
from findit.security.session import Sessions
from findit.store.catalog import Catalog


def test_search_modes_pagination_and_scope(tmp_path):
    settings = replace(load_settings(), runtime=tmp_path)
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local", "Lab", ["txt"])
    other = catalog.create_collection("hidden", "Private", ["txt"])
    for key, text in (("A", b"red fox"), ("B", b"fox red den"), ("C", b"red willow")):
        stage_fixture(catalog, tmp_path, "local", cid, key, "txt", text)
    stage_fixture(catalog, tmp_path, "hidden", other, "hidden", "txt", b"SECRET fox fox")
    generations = Generations(catalog, settings)
    generations.rebuild("local", cid, fixtures=True)
    generations.rebuild("hidden", other, fixtures=True)
    sessions = Sessions()
    app = create_app(settings, catalog=catalog, generations=generations, sessions=sessions, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        headers = login(client, settings, sessions)
        body = {"query": "red", "collection_ids": [cid], "mode": "hybrid", "top_k": 1}
        first = client.post("/api/v1/search", json=body, headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["effective_mode"] == "keyword"
        assert first.json()["warnings"] == ["vector_unavailable"]
        cursor = first.json()["next_cursor"]
        second = client.post("/api/v1/search", json=body | {"cursor":cursor}, headers=headers)
        assert second.json()["items"][0]["did"] != first.json()["items"][0]["did"]
        assert client.post("/api/v1/search", json=body | {"collection_ids":[cid,other]}, headers=headers).status_code == 404
        generations.rebuild("local", cid, fixtures=True)
        assert client.post("/api/v1/search", json=body | {"cursor":cursor}, headers=headers).status_code == 409


def login(client, settings, sessions):
    exchange = client.post("/api/v1/session", json={"ticket":sessions.issue_ticket()},
                           headers={"Origin":settings.origin})
    assert exchange.status_code == 200
    return {"Origin":settings.origin,"X-CSRF-Token":exchange.json()["csrf"]}


def wait_for_job(client, url):
    deadline = time.monotonic()+15
    while time.monotonic() < deadline:
        response = client.get(url)
        assert response.status_code == 200, response.text
        job = response.json()
        if job["state"] not in {"queued","running"}:
            return job
        time.sleep(.1)
    pytest.fail("Job deadline elapsed")


@pytest.mark.skipif(os.environ.get("FINDIT_TEST_WSL") != "1", reason="Requires approved Ubuntu WSL worker")
def test_upload_publish_search_preview_delete(tmp_path):
    settings = replace(load_settings(), runtime=tmp_path)
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    generations = Generations(catalog, settings)
    jobs = Jobs(catalog, 8)
    coordinator = Coordinator(generations, jobs)
    sessions = Sessions()
    app = create_app(settings, catalog=catalog, generations=generations, sessions=sessions,
                     jobs=jobs, coordinator=coordinator, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        headers = login(client, settings, sessions)
        added = client.post("/api/v1/collections", headers=headers | {"Idempotency-Key":"local-doc-collection"},
                            json={"name":"Evidence","visibility":"private","allowed_types":["txt"]})
        cid = added.json()["cid"]
        queued = client.post(
            f"/api/v1/collections/{cid}/imports", headers=headers | {"Idempotency-Key":"local-doc-import-01"},
            files={"files": ("canopy.txt", b"Canopy temperature measured at noon.", "text/plain")},
            data={"metadata":json.dumps({"rights_basis":"owner","confirmed":True,"source_ids":[None]})},
        )
        assert queued.status_code == 202, queued.text
        completed = wait_for_job(client,queued.headers["location"])
        assert completed["state"] == "succeeded", completed
        assert completed["counts"]["added"] == 1
        query = {"query":"canopy", "collection_ids":[cid]}
        response = client.post("/api/v1/search", json=query,headers=headers)
        assert response.status_code == 200, response.text
        hit, = response.json()["items"]
        gid = response.json()["generations"][cid]
        assert hit["highlights"] == [[0,6]]
        preview = client.get(f"/api/v1/chunks/{hit['chunk_id']}?gid={gid}&version={hit['version']}")
        assert preview.json()["display"] == "Canopy temperature measured at noon."
        deletion = client.delete(f"/api/v1/documents/{hit['did']}", headers=headers | {
            "If-Match":f'"{hit["version"]}"',"Idempotency-Key":"purge-local-canopy",
        })
        assert deletion.status_code == 202, deletion.text
        assert client.get(f"/api/v1/chunks/{hit['chunk_id']}?gid={gid}&version={hit['version']}").status_code == 404
        assert wait_for_job(client,deletion.headers["location"])["state"] == "succeeded"
        assert client.post("/api/v1/search", json=query,headers=headers).json()["items"] == []
