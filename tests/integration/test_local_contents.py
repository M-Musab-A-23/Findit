"""Search inside files and by meaning, with synthetic files and a stand-in model."""

from io import BytesIO
import json
import os
import time
from zipfile import ZipFile

import pytest

from findit.files.contents import LocalContents, marked, split
from findit.files.meaning import LocalModel, NotReady, pack
from findit.files.places import make
from findit.files.reader import ReadError, Reader


OFFICE = "http://schemas.openxmlformats.org/"
LINK = OFFICE + "officeDocument/2006/relationships"


def package(parts: dict) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as target:
        for name, text in parts.items():
            target.writestr(name, text)
    return output.getvalue()


def relations(*items) -> str:
    return (f'<Relationships xmlns="{OFFICE}package/2006/relationships">' + "".join(
        f'<Relationship Id="{key}" Type="{LINK}/{kind}" Target="{target}"/>' for key, kind, target in items) + "</Relationships>")


def slides(*texts) -> bytes:
    """Store slides in reverse file order, because only the presentation gives their real order."""
    drawing = f'xmlns:a="{OFFICE}drawingml/2006/main" xmlns:p="{OFFICE}presentationml/2006/main" xmlns:r="{LINK}"'
    last = len(texts)
    parts = {
        "ppt/presentation.xml": f"<p:presentation {drawing}>" + "".join(
            f'<p:sldId r:id="r{number}"/>' for number in range(last)) + "</p:presentation>",
        "ppt/_rels/presentation.xml.rels": relations(
            *((f"r{number}", "slide", f"slides/slide{last - number}.xml") for number in range(last))),
    }
    for number, text in enumerate(texts):
        parts[f"ppt/slides/slide{last - number}.xml"] = f"<p:sld {drawing}><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>"
    return package(parts)


def sheet(name: str, *rows) -> bytes:
    main = f'xmlns="{OFFICE}spreadsheetml/2006/main" xmlns:r="{LINK}"'
    cells = "".join(f'<row r="{number}">' + "".join(f'<c t="inlineStr"><is><t>{cell}</t></is></c>' for cell in row) + "</row>"
                    for number, row in enumerate(rows, 1))
    return package({
        "xl/workbook.xml": f'<workbook {main}><sheets><sheet name="{name}" r:id="a"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": relations(("a", "worksheet", "/xl/worksheets/one.xml")),
        "xl/worksheets/one.xml": f"<worksheet {main}><sheetData>{cells}</sheetData></worksheet>"})


TOPICS = {"food": ("karahi", "tomatoes", "dinner", "cook"), "money": ("worth", "spend", "cost", "invoice"),
          "plants": ("plots", "rainfall", "farm")}


class Model(LocalModel):
    """Places text by topic, so a description finds text that shares no word with it."""
    problem = None

    def encode(self, texts, role, seconds=60):
        if self.problem:
            raise NotReady(self.problem)
        vectors = []
        for text in texts:
            vector = [.01] * 768
            for spot, words in enumerate(TOPICS.values()):
                vector[spot] = 5.0 * sum(word in text.lower() for word in words)
            vectors.append(pack(vector))
        return vectors


FILES = {
    "Documents/final_v2.txt": b"Shaded plots held moisture longer after each rainfall event.",
    "Downloads/L7.pptx": slides("Engineering economics", "Net present worth of two machines"),
    "Downloads/Book1.xlsx": sheet("Term", ("Item", "Cost"), ("Hostel rent", "18000")),
    "Desktop/a1.md": b"# Karahi\n\nHeat oil and add tomatoes.", "Documents/copy/a1.md": b"# Karahi\n\nHeat oil and add tomatoes.",
    "Documents/broken.pdf": b"%PDF-1.4 nothing", "Documents/LICENSE.txt": b"Permission is granted to spend.",
    "Documents/photo.png": b"rainfall",
}


@pytest.fixture
def files(tmp_path):
    home = tmp_path / "home"
    for name, data in FILES.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_bytes(data)
    index = LocalContents(tmp_path / "files.sqlite3", model=Model(), opener=lambda path, reveal: None,
                          locate=lambda: [make(name, home / name, name.lower()) for name in ("Desktop", "Documents", "Downloads")])
    index.home = home
    index.start()
    look(index)
    yield index
    index.close()


def look(files):
    files.scan()
    files.wait()
    settle(files)


def settle(files):
    files._wake.set()
    for _ in range(400):
        now = files.progress()
        if now["read"]["done"] >= now["read"]["total"] and now["meaning"]["done"] >= now["meaning"]["total"]:
            return now
        time.sleep(.025)
    raise AssertionError(now)


def names(files, query, **options):
    return [item["name"] for item in files.find(query, **options)["items"]]


def test_one_remembered_word_finds_the_file_and_its_place(files):
    hit = files.find("moisture")["items"][0]
    assert hit["name"] == "final_v2.txt" and hit["why"] == ["words"]
    start, end = hit["passage"]["highlights"][0]
    assert hit["passage"]["text"][start:end] == "moisture"
    slide = files.find("machines")["items"][0]
    assert slide["name"] == "L7.pptx" and slide["passage"]["location"] == {"slide": 2}
    row = files.find("hostel")["items"][0]
    assert row["name"] == "Book1.xlsx" and row["passage"]["location"]["sheet"] == "Term"
    assert names(files, "machine") == ["L7.pptx"] and names(files, "moist") == ["final_v2.txt"]


def test_a_description_finds_a_file_that_shares_no_word_with_it(files):
    assert names(files, "something for dinner") == []
    found = files.find("something for dinner", meaning=True)
    assert found["meaning"] == "ready" and found["items"][0]["name"] == "a1.md" and found["items"][0]["why"] == ["meaning"]
    assert found["items"][0]["passage"]["text"].startswith("# Karahi")


def test_names_words_and_copies_are_one_list(files):
    found = files.find("a1")
    assert {item["name"] for item in found["items"]} == {"a1.md"} and found["total"] == 2
    karahi = files.find("karahi")
    assert karahi["total"] == 1 and karahi["items"][0]["copies"] == 1
    assert "Desktop" in karahi["items"][0]["folder"]
    assert names(files, "a1", look="contents") == []
    documents = next(place["id"] for place in files.places()["items"] if place["label"] == "Documents")
    assert "copy" in files.find("karahi", place=documents)["items"][0]["folder"]
    assert names(files, "karahi", group="pictures") == [] and names(files, "photo", group="pictures") == ["photo.png"]


def test_cloud_files_are_read_once_they_arrive(files):
    with files._connect() as db:
        db.execute("UPDATE file SET cloud=1 WHERE name='final_v2.txt'")
        db.execute("DELETE FROM reading WHERE file IN (SELECT id FROM file WHERE cloud=1)")
    settle(files)
    assert files.progress()["read"]["skipped"]["cloud_only"] == 1 and names(files, "moisture") == []
    look(files)
    assert names(files, "moisture") == ["final_v2.txt"]


def test_documents_come_before_source_files(files):
    for name in ("Desktop/budget.py", "Documents/budget plan.docx"):
        (files.home / name).write_bytes(b"x")
    look(files)
    assert names(files, "budget") == ["budget plan.docx", "budget.py"]


def test_unreadable_files_keep_their_names_and_reasons(files):
    assert files.progress()["read"]["skipped"] == {"boilerplate": 1, "malformed": 1}
    assert names(files, "broken") == ["broken.pdf"] and names(files, "permission") == []


def test_changes_are_followed_and_unchanged_files_are_not_read_again(files):
    reads = []
    original = files.reader.read
    files.reader.read = lambda *request: reads.append(request[0]) or original(*request)
    look(files)
    assert reads == []
    (files.home / "Documents/final_v2.txt").write_bytes(b"Nothing but bananas now.")
    (files.home / "Desktop/a1.md").unlink()
    look(files)
    assert reads == ["txt"] and names(files, "moisture") == [] and names(files, "bananas") == ["final_v2.txt"]
    assert files.find("karahi")["items"][0]["copies"] == 0


def test_text_of_a_hidden_drawer_is_removed(files):
    files.hide(next(place["id"] for place in files.places()["items"] if place["label"] == "Downloads"), True)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with files._connect() as db:
            left = db.execute("SELECT count(*) FROM text WHERE id NOT IN (SELECT text FROM reading WHERE text IS NOT NULL)").fetchone()[0]
        if not left and not files._untidy:
            break
        time.sleep(.05)
    assert left == 0
    time.sleep(.2)
    files.close()
    kept = files.database.read_bytes().lower()
    assert b"moisture" in kept and b"hostel" not in kept


def test_reading_and_meaning_can_be_turned_off(files):
    files.choose("meaning", False)
    assert files.find("something for dinner", meaning=True)["meaning"] == "off"
    files.choose("read", False)
    assert names(files, "moisture") == [] and names(files, "final") == ["final_v2.txt"]
    files.choose("read", True)
    files.choose("meaning", True)
    settle(files)
    assert names(files, "moisture") == ["final_v2.txt"]


def test_a_missing_model_leaves_names_and_words_working(files):
    files.model.problem = "low_memory"
    found = files.find("moisture", meaning=True)
    assert found["meaning"] == "low_memory" and found["items"][0]["name"] == "final_v2.txt"


@pytest.mark.parametrize("query", ['"', "*", "AND", "a:b", "-x", "()", "NEAR(a b)", "ہوا", "x" * 400, "\x02"])
def test_any_text_is_a_safe_query(files, query):
    assert files.find(query, meaning=True)["total"] >= 0


def test_the_reader_refuses_files_network_and_programs(tmp_path):
    probe = tmp_path / "probe.py"
    secret = tmp_path / "secret.txt"
    secret.write_text("x")
    probe.write_text(f'''
import os, socket, subprocess, sys
from findit.files import reader
reader._restrict()
def refused(call):
    try:
        call()
    except PermissionError:
        return True
    return False
print(all([refused(lambda: open({str(secret)!r})), refused(lambda: open({str(tmp_path / "new")!r}, "w")),
           refused(socket.socket), refused(lambda: subprocess.run([sys.executable, "-V"])),
           refused(lambda: os.system("echo")), refused(lambda: os.remove({str(secret)!r}))]))
''')
    import subprocess
    import sys
    from findit.config import PROJECT_ROOT
    result = subprocess.run([sys.executable, "-B", str(probe)], capture_output=True, text=True, cwd=PROJECT_ROOT,
                            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)})
    assert result.stdout.strip() == "True", result.stderr


def test_the_reader_recovers_from_a_slow_or_dead_helper():
    reader = Reader()
    try:
        assert reader.read("txt", b"one")["parts"][0][0] == "one"
        assert reader.limited
        reader._child.kill()
        reader._child.wait()
        with pytest.raises(ReadError, match="reader_stopped"):
            reader.read("txt", b"two")
        assert reader.read("txt", b"three")["parts"][0][0] == "three"
        reader.seconds = .000001
        reader.close()
        with pytest.raises(ReadError, match="too_slow"):
            reader.read("txt", b"four")
        reader.seconds = 30
        assert reader.read("txt", b"line one\nline tw", True)["partial"]
    finally:
        reader.close()


def test_passages_keep_pages_apart_and_cut_long_text():
    pages = split([["one", {"page": 1}], ["two", {"page": 2}]])
    assert pages == [("one", {"page": 1}), ("two", {"page": 2})]
    lines = split([["a", {"line_start": 1, "line_end": 1}], ["b", {"line_start": 3, "line_end": 4}]])
    assert lines == [("a\nb", {"line_start": 1, "line_end": 4})]
    long = split([["word " * 1000, {"page": 1}]])
    assert len(long) > 4 and "".join(body for body, _ in long).replace(" ", "") == "word" * 1000
    assert marked("a \x02b\x03 c") == ("a b c", [[2, 3]])


def test_the_model_is_checked_before_use(monkeypatch):
    replies = {"/api/tags": {"models": [
        {"name": "qwen2.5:3b", "digest": "357c", "details": {"family": "qwen2"}},
        {"name": "nomic-embed-text:latest", "digest": "0a10", "details": {"family": "nomic-bert"}}]}, "/api/ps": {"models": []}}
    model = LocalModel(memory=lambda: 1024 ** 3)
    monkeypatch.setattr(model, "_request", lambda path, body=None, seconds=5: replies[path])
    with pytest.raises(NotReady, match="low_memory"):
        model.encode(["x"], "search_query")
    replies["/api/ps"] = replies["/api/tags"]
    replies["/api/embed"] = {"embeddings": [[.5] * 768]}
    assert len(model.encode(["x"], "search_query")[0]) == 768
    other = LocalModel(memory=lambda: 8 * 1024 ** 3)
    monkeypatch.setattr(other, "_request", lambda path, body=None, seconds=5: {"models": [{"name": "nomic-embed-text-other", "digest": "y"}]})
    with pytest.raises(NotReady, match="no_model"):
        other.check()


def test_contents_api(files):
    from contextlib import nullcontext
    from fastapi.testclient import TestClient
    from findit.app import create_app
    from findit.config import load_settings
    from findit.security.session import Sessions
    settings, sessions = load_settings(), Sessions()
    with TestClient(create_app(settings, files=files, sessions=sessions, lease=lambda _: nullcontext()),
                    base_url=settings.origin) as client:
        origin = {"Origin": settings.origin}
        grant = client.post("/api/v1/session", json={"ticket": sessions.issue_ticket()}, headers=origin).json()
        client.headers.update(origin | {"X-CSRF-Token": grant["csrf"]})
        found = client.post("/api/v1/files/find", json={"query": "moisture", "meaning": True}).json()
        assert found["items"][0]["name"] == "final_v2.txt" and json.dumps(found)
        assert client.get("/api/v1/files/progress").json()["read"]["searchable"] == 5
        assert client.post("/api/v1/files/settings", json={"name": "meaning", "on": False}).status_code == 204
        assert client.post("/api/v1/files/settings", json={"name": "other", "on": False}).status_code == 422


def test_less_memory_is_a_choice_that_lasts(files, tmp_path):
    assert files.progress()["meaning"]["needed"] == 2 * 1024 ** 3
    files.choose("less_memory", True)
    assert files.progress()["meaning"]["needed"] == 1024 ** 3 and files.find("something for dinner", meaning=True)["total"] == 1
    again = LocalContents(files.database, model=Model(), locate=files.locate)
    with again._connect() as db:
        again._prepare(db)
    assert again.model.floor == 1024 ** 3


def test_descriptions_prefer_files_that_hold_more_of_the_words(files):
    long = "The ray of light. " * 40
    (files.home / "Documents/optics.txt").write_text(long)
    (files.home / "Documents/thesis.txt").write_text("Chest X-ray diagnosis project with several models.")
    look(files)
    assert names(files, "file where I described my X-ray project")[0] == "thesis.txt"
    assert names(files, "X-ray") == ["thesis.txt"]


def test_a_thick_book_does_not_beat_a_short_file_about_the_topic(files):
    filler = "Unrelated chapter text about nothing in particular. " * 30
    (files.home / "Documents/book.txt").write_text(
        "\n\n".join(f"{filler}\n\n{word} appears here once." for word in ("customers", "leaving", "company", "monthly")))
    (files.home / "Documents/churn.txt").write_text("Predict which customers are leaving the company soon.")
    look(files)
    assert names(files, "customers leaving a company every monthly cycle")[0] == "churn.txt"
