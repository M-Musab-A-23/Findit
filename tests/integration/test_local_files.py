"""Drawers, name search and opening files on a synthetic home folder."""

from contextlib import nullcontext
from datetime import datetime, timezone
import os

from fastapi.testclient import TestClient
import pytest

from findit.app import create_app
from findit.config import load_settings
from findit.files.names import LocalFiles
from findit.files.places import detect, make
from findit.security.session import Sessions


FILES = {
    "Desktop/budget 2026.xlsx": 3, "Desktop/notes.txt": 2,
    "D/Projects/Findit/report.docx": 4, "D/Projects/Findit/run.bat": 1, "D/Projects/web/node_modules/x/index.js": 1,
    "D/VAR Labs/VAR_Lab08/Report_final.docx": 5, "D/VAR Labs/VAR_Lab08/résumé.PDF": 5, "D/Windows/system.txt": 1,
    "D/Projects/Windows/screens.png": 1, "D/keys/server.pem": 1, "D/keys/id_rsa": 1, "D/.git/config": 1, "D/.env": 1,
}


@pytest.fixture
def home(tmp_path):
    for name, size in FILES.items():
        path = tmp_path / "home" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    return tmp_path / "home"


@pytest.fixture
def files(home, tmp_path):
    opened = []
    index = LocalFiles(tmp_path / "files.sqlite3", opener=lambda path, reveal: opened.append((path, reveal)),
                       locate=lambda: [make("D drive", home / "D", "drive"), make("Desktop", home / "Desktop", "desktop")])
    index.opened = opened
    index.start()
    yield index
    index.close()


def look(files):
    files.scan()
    files.wait()
    return {place["label"]: place for place in files.places()["items"]}


def names(files, query, **options):
    return [item["name"] for item in files.search(query, **options)["items"]]


def test_nothing_is_read_before_a_person_asks(files):
    assert files.places() == {"state": "new", "items": []} and not files.scanning


def test_scan_skips_system_clutter_and_key_files(files):
    places = look(files)
    assert places["Desktop"]["files"] == 2 and places["D drive"]["files"] == 5
    assert places["D drive"]["state"] == "ready"
    for hidden in ("index.js", "system", "server.pem", "id_rsa", "config", ".env"):
        assert names(files, hidden) == []
    assert names(files, "screens") == ["screens.png"]


def test_words_match_names_and_folders_in_any_order(files):
    look(files)
    assert names(files, "report")[0] == "report.docx"
    assert set(names(files, "report")) == {"report.docx", "Report_final.docx"}
    assert names(files, "lab08 report") == names(files, "FINAL report") == ["Report_final.docx"]
    assert names(files, "RÉSUMÉ") == ["résumé.PDF"]
    assert names(files, "%") == names(files, "nothing here") == names(files, "  ") == []
    found = files.search("var")
    assert found["items"] == [] and [item["name"] for item in found["folders"]] == ["VAR Labs", "VAR_Lab08"]


def test_filters_and_pages(files, home):
    os.utime(home / "Desktop/notes.txt", (0, 0))
    places = look(files)
    assert names(files, "o", place=places["Desktop"]["id"]) == ["notes.txt"]
    assert names(files, "s", group="pictures") == ["screens.png"]
    assert "notes.txt" not in names(files, "t", modified_from=datetime(2020, 1, 1, tzinfo=timezone.utc))
    seen, offset = [], 0
    while offset is not None:
        page = files.search("e", offset=offset, limit=2)
        seen += [item["id"] for item in page["items"]]
        offset = page["next"]
    assert len(seen) == len(set(seen)) == page["total"] == sum(page["places"].values())


def test_browsing_follows_folders(files):
    drive = look(files)["D drive"]["id"]
    top = files.entries(drive, None, 0, 50)
    assert [item["name"] for item in top["folders"]] == ["keys", "Projects", "VAR Labs"]
    projects = files.entries(drive, int(top["folders"][1]["id"]), 0, 50)
    findit = files.entries(drive, int(projects["folders"][0]["id"]), 0, 1)
    assert [step["name"] for step in findit["trail"]] == ["D drive", "Projects", "Findit"]
    assert [item["name"] for item in findit["files"]] == ["report.docx"] and findit["next"] == 1 and findit["count"] == 2


def test_rescan_follows_changes_and_keeps_ids(files, home):
    look(files)
    before = files.search("budget")["items"][0]["id"]
    (home / "Desktop/notes.txt").unlink()
    (home / "Desktop/new idea.md").write_text("x")
    look(files)
    assert files.search("budget")["items"][0]["id"] == before
    assert names(files, "notes") == [] and names(files, "idea") == ["new idea.md"]


def test_a_missing_drive_keeps_its_names(files, home):
    look(files)
    (home / "Desktop").rename(home / "Away")
    assert look(files)["Desktop"]["state"] == "missing" and names(files, "budget") == ["budget 2026.xlsx"]
    with pytest.raises(LookupError):
        files.open(int(files.search("budget")["items"][0]["id"]), False)


def test_hidden_drawers_forget_their_names(files):
    desktop = look(files)["Desktop"]["id"]
    files.hide(desktop, True)
    assert names(files, "budget") == []
    look(files)
    assert names(files, "budget") == []
    files.hide(desktop, False)
    files.wait()
    assert names(files, "budget") == ["budget 2026.xlsx"]


def test_an_added_folder_becomes_its_own_drawer(files, home):
    look(files)
    files.add(f'"{home / "D" / "VAR Labs"}"')
    files.wait()
    places = {place["label"]: place["files"] for place in files.places()["items"]}
    assert places == {"D drive": 3, "Desktop": 2, "VAR Labs": 2}
    assert files.search("final")["total"] == 1
    for bad in ("relative", str(home / "none"), "\\\\server\\share"):
        with pytest.raises(LookupError):
            files.add(bad)


@pytest.mark.skipif(os.name == "nt", reason="Creating links needs extra rights on Windows")
def test_links_are_not_followed(files, home):
    (home / "Desktop/loop").symlink_to(home, target_is_directory=True)
    (home / "Desktop/link.txt").symlink_to(home / "D/.env")
    assert look(files)["Desktop"]["files"] == 2


def test_api_needs_a_session_and_never_runs_programs(files, home, tmp_path):
    settings, sessions = load_settings(), Sessions()
    app = create_app(settings, files=files, sessions=sessions, lease=lambda _: nullcontext())
    with TestClient(app, base_url=settings.origin) as client:
        assert client.get("/api/v1/places").status_code == 401
        origin = {"Origin": settings.origin}
        grant = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()}, headers=origin).json()
        assert client.post("/api/v1/places/scan", json={}, headers=origin).status_code == 403
        client.headers.update(origin | {"X-CSRF-Token": grant["csrf"]})
        assert client.post("/api/v1/places/scan", json={}).json() == {"started": True}
        files.wait()
        assert client.get("/api/v1/places").json()["state"] == "ready"

        def find(query):
            return client.post("/api/v1/files/search", json={"query": query}).json()["items"][0]

        def act(identity, how):
            return client.post("/api/v1/files/open", json={"id": identity, "how": how}).status_code

        script, sheet = find("run.bat"), find("budget")
        assert sheet["can_open"] and not script["can_open"]
        assert (act(sheet["id"], "open"), act(script["id"], "open"), act(script["id"], "reveal")) == (204, 403, 204)
        assert files.opened == [(str(home / "Desktop/budget 2026.xlsx"), False),
                                (str(home / "D/Projects/Findit/run.bat"), True)]
        assert act("12", "open") == 404 and act("../x", "open") == 422
        assert client.post("/api/v1/places", json={"path": "nowhere"}).status_code == 404


def test_detected_places_exist():
    places = detect()
    assert all(os.path.isdir(place.path) for place in places) and len({place.id for place in places}) == len(places)


def test_unknown_pages_and_built_files(tmp_path):
    settings = load_settings()
    with TestClient(create_app(settings, lease=lambda _: nullcontext()), base_url=settings.origin) as client:
        assert client.get("/api/v1/places").headers["cache-control"] == "no-store"
        assert client.get("/nowhere").status_code == client.get("/assets/none.js").status_code == 404
        assert client.get("/assets/none.js").headers["cache-control"] == "no-store"


def test_unity_output_is_left_out(files, home):
    for name in ("Assets/player.cs", "Assets/player.cs.meta", "ProjectSettings/tags.txt", "Library/cache.png", "Logs/run.txt"):
        (home / "D/Game" / name).parent.mkdir(parents=True, exist_ok=True)
        (home / "D/Game" / name).write_text("x")
    look(files)
    assert names(files, "player") == ["player.cs"] and names(files, "tags") == ["tags.txt"]
    assert names(files, "cache") == names(files, "run.txt") == []


def test_an_earlier_index_is_rebuilt(home, tmp_path):
    import sqlite3
    from findit.files.names import SCHEMA
    old = sqlite3.connect(tmp_path / "files.sqlite3")
    old.executescript(SCHEMA.replace("cloud INTEGER NOT NULL", "scan INTEGER NOT NULL"))
    place = make("Desktop", home / "Desktop", "desktop")
    old.execute("INSERT INTO place(id,label,path,kind,position,scanned_at) VALUES(?,?,?,?,0,'2099-01-01T00:00:00+00:00')",
                (place.id, place.label, place.path, place.kind))
    old.execute("INSERT INTO file VALUES(1,'x',1,'old','old','',1,1,1)")
    old.commit()
    old.close()
    index = LocalFiles(tmp_path / "files.sqlite3", locate=lambda: [place])
    index.start()
    index.wait()
    try:
        assert names(index, "budget") == ["budget 2026.xlsx"] and names(index, "old") == []
    finally:
        index.close()


def test_a_drawer_hidden_or_added_during_a_pass_is_respected(files, home, monkeypatch):
    from threading import Event
    look(files)
    desktop = next(place["id"] for place in files.places()["items"] if place["label"] == "Desktop")
    begun, go = Event(), Event()
    real = files._scan

    def paused(place, roots):
        if not go.is_set():
            begun.set()
            go.wait(5)
        real(place, roots)

    monkeypatch.setattr(files, "_scan", paused)
    files.scan()
    assert begun.wait(5)
    # The pass already holds Desktop in its list of drawers.
    files.hide(desktop, True)
    files.add(str(home / "D" / "VAR Labs"))
    go.set()
    files.wait()
    places = {place["label"]: place for place in files.places()["items"]}
    assert names(files, "budget") == [] and places["Desktop"]["files"] == 0
    assert places["VAR Labs"]["files"] == 2 and not files.scanning
