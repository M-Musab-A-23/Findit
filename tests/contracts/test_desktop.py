"""Starting, handing over and closing the packaged app."""

from contextlib import nullcontext
from dataclasses import replace
import json
import os
import sys
from threading import Event, Thread

from fastapi.testclient import TestClient
import pytest

from findit import config, desktop, launch, runtime
from findit.app import create_app
from findit.security.session import Sessions


@pytest.fixture
def settings(tmp_path):
    return replace(config.load_settings(), runtime=tmp_path)


def test_a_second_start_opens_the_window_of_the_first(settings):
    stop, opened = Event(), Event()
    watcher = Thread(target=launch.watch_requests, args=(settings, stop, opened.set))
    watcher.start()
    try:
        assert launch.hand_over(settings, 5) and opened.wait(5)
    finally:
        stop.set()
        watcher.join()
    assert not launch.hand_over(settings, .3)
    assert not (settings.runtime / launch.OPEN_REQUEST).exists()


def test_packaged_data_sits_beside_the_program_or_where_the_pointer_says(tmp_path, monkeypatch):
    program = tmp_path / "Findit" / "Findit.exe"
    program.parent.mkdir()
    monkeypatch.setattr(config, "PACKAGED", True)
    monkeypatch.setattr(sys, "executable", str(program))
    assert config.data_folder(config.PROJECT_ROOT) == program.parent / ".findit"
    pointer = program.parent / config.DATA_POINTER
    pointer.write_text(f"{tmp_path / 'kept'}\r\n", encoding="utf-8-sig")
    assert config.data_folder(config.PROJECT_ROOT) == tmp_path / "kept"
    pointer.write_text("relative")
    with pytest.raises(ValueError):
        config.data_folder(config.PROJECT_ROOT)
    assert config.data_folder(tmp_path) == tmp_path / ".findit"


def test_a_new_data_folder_is_private(tmp_path):
    target = tmp_path / "data"
    runtime.prepare_private_directory(target)
    runtime.check_private_directory(target)
    (target / "kept.txt").write_text("x")
    runtime.prepare_private_directory(target)
    assert (target / "kept.txt").exists()


def test_only_a_signed_in_window_can_close_findit():
    settings, sessions, closed = config.load_settings(), Sessions(), []
    app = create_app(settings, sessions=sessions, lease=lambda _: nullcontext(), stop=lambda: closed.append(True))
    with TestClient(app, base_url=settings.origin) as client:
        headers = {"Origin": settings.origin}
        assert client.post("/api/v1/quit", json={}, headers=headers).status_code == 401
        csrf = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()}, headers=headers).json()["csrf"]
        assert client.post("/api/v1/quit", json={}, headers=headers).status_code == 403 and not closed
        assert client.post("/api/v1/quit", json={}, headers=headers | {"X-CSRF-Token": csrf}).status_code == 202
    assert closed == [True]


def test_the_check_covers_the_reader_and_the_index(settings):
    report = desktop.check(settings)
    assert report["works"], json.dumps(report)


@pytest.mark.skipif(os.name != "nt", reason="needs the Windows browsers")
def test_a_browser_for_the_window_is_found():
    assert desktop.find_browser()
