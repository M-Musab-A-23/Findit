from contextlib import nullcontext
from dataclasses import replace
import json

from fastapi.testclient import TestClient

from findit.app import create_app
from findit.config import load_settings
from findit.ingest.jobs import Jobs
from findit.security.session import Sessions
from findit.store.catalog import Catalog


def test_bounded_multipart_consent_replay_and_cancellation(tmp_path):
    settings = replace(load_settings(), runtime=tmp_path, file_mib=1, batch_mib=2)
    catalog = Catalog(tmp_path / "catalog.sqlite3")
    sessions = Sessions()
    jobs = Jobs(catalog, 8)
    app = create_app(settings, sessions=sessions, catalog=catalog, jobs=jobs, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        response = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()},
                               headers={"Origin": settings.origin})
        headers = {"Origin": settings.origin, "X-CSRF-Token": response.json()["csrf"],
                   "Idempotency-Key": "create-collection-key"}
        data = {"name": "Test collection", "visibility": "private", "allowed_types": ["txt"]}
        created = client.post("/api/v1/collections", json=data, headers=headers)
        assert created.status_code == 201, created.text
        assert client.post("/api/v1/collections", json=data, headers=headers).json() == created.json()
        assert client.post("/api/v1/collections", json=data | {"name": "Changed"}, headers=headers).status_code == 409
        endpoint = f"/api/v1/collections/{created.json()['cid']}/imports"
        headers["Idempotency-Key"] = "upload-collection-key"
        metadata = {"rights_basis": "owner", "confirmed": True, "source_ids": [None]}
        files = [("files", ("test.txt", b"Synthetic material", "text/plain"))]
        invalid = client.post(endpoint, data={"metadata": json.dumps(metadata | {"confirmed": False})},
                              files=files, headers=headers)
        assert invalid.status_code == 422
        too_large = client.post(endpoint, data={"metadata": json.dumps(metadata)},
                                files=[("files", ("large.txt", b"x" * (1024 * 1024 + 1), "text/plain"))], headers=headers)
        assert too_large.status_code == 413
        first = client.post(endpoint, data={"metadata": json.dumps(metadata)}, files=files, headers=headers)
        assert first.status_code == 202, first.text
        repeated = client.post(endpoint, data={"metadata": json.dumps(metadata)}, files=files, headers=headers)
        assert repeated.json()["job_id"] == first.json()["job_id"]
        assert len(list((tmp_path / "staging").iterdir())) == 1
        url = first.headers["location"]
        cancelled = client.post(url + "/cancel", json={}, headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] == "cancelled"
        assert client.get(url).json()["counts"]["cancelled"] == 1
        assert list((tmp_path / "staging").iterdir()) == []
