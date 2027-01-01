from contextlib import nullcontext
from time import perf_counter
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.config import load_settings
from findit.security.session import COOKIE, Sessions


@pytest.fixture
def local():
    settings = load_settings()
    sessions = Sessions()
    app = create_app(settings, sessions=sessions, lease=lambda path: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        yield client, sessions, settings.origin


def test_liveness_and_protected_readiness(local):
    client, sessions, origin = local
    start = perf_counter()
    response = client.get("/api/v1/health/live")
    assert perf_counter() - start < 5
    assert response.json() == {"status": "ok", "api": 1}
    assert response.headers["cache-control"] == "no-store"
    UUID(response.headers["x-request-id"])
    assert client.get("/api/v1/health/ready").status_code == 401
    client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()}, headers={"Origin": origin})
    unavailable = client.get("/api/v1/health/ready")
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "index_unavailable"


def test_ticket_csrf_and_logout(local):
    client, sessions, origin = local
    ticket = sessions.issue_ticket()
    request = {"json": {"ticket": ticket}, "headers": {"Origin": origin}}
    response = client.post("/api/v1/session", **request)
    assert response.status_code == 200, response.json()
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Domain=" not in cookie
    assert COOKIE in client.cookies
    assert client.post("/api/v1/session", **request).status_code == 401
    assert client.delete("/api/v1/session", headers={"Origin": origin}).status_code == 403
    assert client.delete("/api/v1/session", headers={
        "Origin": origin, "X-CSRF-Token": response.json()["csrf"]
    }).status_code == 204
    assert COOKIE not in client.cookies
    assert client.get("/api/v1/health/ready").status_code == 401


@pytest.mark.parametrize("headers", [{"Host": "invalid.test"}, {"Origin": "http://invalid.test"}, {}])
def test_origin_boundary_does_not_consume_ticket(local, headers):
    client, sessions, origin = local
    ticket = sessions.issue_ticket()
    body = {"ticket": ticket}
    assert client.post("/api/v1/session", json=body, headers=headers).status_code == 403
    assert client.post("/api/v1/session", json=body, headers={"Origin": origin}).status_code == 200


@pytest.mark.parametrize(("body", "media", "expected"), [
    ("{", "application/json", 400),
    ('{"ticket":"value","extra":1}', "application/json", 422),
    ("x" * 32769, "application/json", 413),
    ("x", "text/plain", 415),
], ids=["malformed", "unknown-field", "too-large", "wrong-media"])
def test_payload_boundary(local, body, media, expected):
    client, _, origin = local
    response = client.post("/api/v1/session", content=body,
                           headers={"Origin": origin, "Content-Type": media})
    assert response.status_code == expected, response.text
    assert set(response.json()) == {"error"}
