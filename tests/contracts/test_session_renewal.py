"""Sessions last while they are used, up to a fixed maximum."""

from contextlib import nullcontext

from fastapi.testclient import TestClient

from findit.app import create_app
from findit.config import load_settings
from findit.security.session import SESSION_SECONDS, Sessions


def test_activity_extends_the_session_up_to_the_maximum():
    now = [0.0]
    sessions = Sessions(lambda: now[0])
    session = sessions.exchange(sessions.issue_ticket())
    while now[0] < 12 * 3600 - 1200:
        now[0] += 1200
        assert sessions.authenticate(session.id) == session
    now[0] = 12 * 3600
    assert sessions.authenticate(session.id) is None


def test_idle_session_expires_and_wrong_tokens_do_not_extend_it():
    now = [0.0]
    sessions = Sessions(lambda: now[0])
    session = sessions.exchange(sessions.issue_ticket())
    now[0] = SESSION_SECONDS - 1
    assert sessions.authenticate("wrong") is None
    now[0] = SESSION_SECONDS
    assert sessions.authenticate(session.id) is None


def test_browser_keeps_the_cookie_past_the_idle_window():
    now = [0.0]
    settings, sessions = load_settings(), Sessions(lambda: now[0])
    app = create_app(settings, sessions=sessions, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        reply = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()},
                            headers={"Origin": settings.origin})
        assert "Max-Age=43200" in reply.headers["set-cookie"]
        now[0] = 1700
        assert client.get("/api/v1/session").json()["expires_in"] == 1800
        now[0] = 1860
        assert client.get("/api/v1/models").status_code == 200
        now[0] = 1860 + 1800
        expired = client.get("/api/v1/models")
        assert expired.status_code == 401
        assert "Open Findit again" in expired.json()["error"]["message"]


def test_enter_in_the_terminal_issues_a_working_link():
    from threading import Event
    from findit.launch import offer_links
    sessions, stop, lines = Sessions(), Event(), []
    keys = iter(["x", "\n", "\r"])

    def read_key():
        try:
            return next(keys)
        except StopIteration:
            stop.set()
            return None

    offer_links(sessions, "http://127.0.0.1:8765", stop, read_key=read_key, show=lines.append)
    assert len(lines) == 2
    old, new = (line.partition("#ticket=")[2].split()[0] for line in lines)
    assert sessions.exchange(old) is None
    assert sessions.exchange(new) is not None
