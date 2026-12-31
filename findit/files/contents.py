"""Search files by the words inside them and by what they are about, together with their names."""

from collections import defaultdict
from datetime import datetime
from hashlib import blake2b
import json
import os
import re
import sqlite3
from threading import Event, Thread
from time import monotonic

from findit.files.meaning import FLOOR, LEAST, LEAST_SHORT, LOW_FLOOR, LocalModel, NotReady, Vectors
from findit.files.names import CLOUD_ONLY, GROUPS, LocalFiles
from findit.files.reader import BINARY, PLAIN_BYTES, READABLE, ReadError, Reader
from findit.files.spelling import suggest


SCHEMA = """
CREATE TABLE IF NOT EXISTS reading(
  file INTEGER PRIMARY KEY, size INTEGER NOT NULL, modified INTEGER NOT NULL, text INTEGER, code TEXT);
CREATE INDEX IF NOT EXISTS reading_text ON reading(text);
CREATE TABLE IF NOT EXISTS text(
  id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE, partial INTEGER NOT NULL, embedded INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS passage(id INTEGER PRIMARY KEY, text INTEGER NOT NULL, location TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS passage_text ON passage(text);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, tokenize='porter unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS vector(
  id INTEGER PRIMARY KEY AUTOINCREMENT, text INTEGER NOT NULL, passage INTEGER, data BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS vector_text ON vector(text);
"""

PASSAGE = 900
PASSAGES = 3000
GIST = 1500
SECTIONS = 3
# The text of these is the same in thousands of projects and only hides real results.
BOILERPLATE = re.compile(r"^(licen[sc]e|copying|notice|third.?party.*|cmakelists|requirements.*|robots)(\.\w+)?$")
COMMON = set(
    "a about an and any are as at be been but by can did do does for from had has have how i in into is it its me my of on "
    "or our so some that the their them then there these they this to was we were what when where which who will with you "
    "your file files document documents find search show something thing talk talks explain explains explained describe "
    "describes described wrote written made called named".split())
TERM = re.compile(r"\w+(?:[-'’.]\w+)*")
PRIORITY = ("desktop", "documents", "downloads", "onedrive", "folder", "pictures", "drive")
EVERYDAY = {ext for name, group in GROUPS.items() if name != "code" for ext in group}
OPEN, CLOSE = "\x02", "\x03"


def split(parts: list) -> list[tuple[str, dict]]:
    """Join short parts and cut long ones, keeping where each passage starts."""
    passages: list[tuple[str, dict]] = []
    body, place = "", {}

    def flush():
        nonlocal body
        if body.strip():
            passages.append((body.strip(), place))
        body = ""

    for text, location in parts:
        fixed = "page" in location or "slide" in location or location.get("sheet") != place.get("sheet")
        if body and (fixed or len(body) + len(text) > PASSAGE):
            flush()
        if not body:
            place = dict(location)
        elif "line_end" in location:
            place["line_end"] = location["line_end"]
        elif "row_end" in location:
            place["row_end"] = location["row_end"]
        body = f"{body}\n{text}" if body else text
        while len(body) > PASSAGE * 4 // 3:
            cut = max(body.rfind(mark, PASSAGE // 2, PASSAGE) for mark in ("\n", ". ", " "))
            cut = PASSAGE if cut < 0 else cut + 1
            passages.append((body[:cut].strip(), dict(place)))
            body = body[cut:]
        if len(passages) >= PASSAGES:
            break
    flush()
    return [item for item in passages if item[0]][:PASSAGES]


def marked(text: str) -> tuple[str, list[list[int]]]:
    """Turn marker characters into plain text and character ranges."""
    plain, ranges, start = [], [], 0
    for character in text:
        if character == OPEN:
            start = len(plain)
        elif character == CLOSE:
            ranges.append([start, len(plain)])
        else:
            plain.append(character)
    return "".join(plain), ranges


class LocalContents(LocalFiles):
    def __init__(self, database, *, model: LocalModel | None = None, reader: Reader | None = None, **options):
        super().__init__(database, **options)
        self.reader = reader or Reader()
        self.model = model or LocalModel()
        self.vectors = Vectors(self._connect)
        self._wake = Event()
        self._worker: Thread | None = None
        self._meaning = "starting"
        self._now = ""
        self._untidy = False
        self._retry = 0.0

    def _prepare(self, db) -> None:
        db.executescript(SCHEMA)
        row = db.execute("SELECT value FROM setting WHERE name='less_memory'").fetchone()
        self.model.floor = LOW_FLOOR if row and row["value"] == "on" else FLOOR

    # Background work

    def start(self) -> None:
        super().start()
        self._worker = Thread(target=self._work, name="findit-reader", daemon=True)
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        self.reader.close()
        if self._worker is not None:
            self._worker.join()
        self.model.close()
        super().close()

    def _finish(self, place: str, state: str) -> None:
        super()._finish(place, state)
        self._wake.set()

    def hide(self, place: str, hidden: bool) -> None:
        super().hide(place, hidden)
        self._untidy = True
        self._wake.set()

    def setting(self, name: str) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT value FROM setting WHERE name=?", (name,)).fetchone()
        return row is None or row["value"] == "on"

    def choose(self, name: str, on: bool) -> None:
        with self._connect() as db:
            db.execute("INSERT INTO setting VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                       (name, "on" if on else "off"))
            if name == "less_memory":
                self.model.floor = LOW_FLOOR if on else FLOOR
                self._retry = 0.0
            elif not on:
                db.execute("DELETE FROM vector")
                db.execute("UPDATE text SET embedded=0")
            if not on and name == "read":
                for table in ("reading", "passage", "words", "text"):
                    db.execute(f"DELETE FROM {table}")
        self._untidy = self._untidy or not on
        self._wake.set()

    def _work(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                reading = self.setting("read")
                busy = reading and self._read_next()
                if self._untidy or reading and not busy:
                    more = self._clean()
                    if self._untidy and not more:
                        self._untidy = False
                        self._erase()
                    busy = busy or more
                # Both advance together, so the most used places can be described early on.
                if reading and self.setting("meaning") and monotonic() >= self._retry:
                    for _ in range(5 if busy else 1):
                        if not self._embed_next():
                            break
                        busy = True
            except (sqlite3.Error, OSError):
                busy = False
            self._now = "" if not busy else self._now
            if busy:
                # Leaves the disk and the database free for a person who is searching.
                self._stop.wait(.01)
            else:
                self._wake.wait(30)

    def _read_next(self) -> bool:
        marks = ",".join("?" * len(READABLE))
        order = " ".join(f"WHEN '{kind}' THEN {rank}" for rank, kind in enumerate(PRIORITY))
        with self._connect() as db:
            # These can be settled together, without looking at each file.
            db.execute(
                f"INSERT INTO reading SELECT f.id,f.size,f.modified,NULL,'cloud_only' FROM file f LEFT JOIN reading r "
                f"ON r.file=f.id WHERE f.cloud=1 AND f.ext IN ({marks}) AND (r.file IS NULL OR r.size<>f.size OR "
                f"r.modified<>f.modified) ON CONFLICT(file) DO UPDATE SET size=excluded.size,modified=excluded.modified,"
                f"text=NULL,code='cloud_only'", READABLE)
            rows = db.execute(
                f"SELECT f.id,f.name,f.ext,f.size,f.modified,f.cloud,d.path FROM file f JOIN place p ON p.id=f.place "
                f"JOIN folder d ON d.id=f.folder LEFT JOIN reading r ON r.file=f.id WHERE f.ext IN ({marks}) "
                f"AND (r.file IS NULL OR r.size<>f.size OR r.modified<>f.modified) "
                f"ORDER BY CASE p.kind {order} ELSE 9 END,f.modified DESC LIMIT 20", READABLE).fetchall()
        for row in rows:
            if self._stop.is_set():
                return False
            self._now = row["name"]
            parts, code, partial = [], None, False
            try:
                reply = self._read(row)
                parts, partial = split(reply["parts"]), reply["partial"]
                code = None if parts else "no_text"
            except ReadError as error:
                code = str(error)
            except OSError:
                code = "not_available"
            if self._stop.is_set():
                return False
            self._store(row, parts, code, partial)
        return bool(rows)

    def _read(self, row) -> dict:
        path = os.path.join(row["path"], row["name"])
        if row["cloud"]:
            raise ReadError("cloud_only")
        if not row["size"]:
            raise ReadError("empty")
        if BOILERPLATE.match(row["name"].casefold()):
            raise ReadError("boilerplate")
        info = os.lstat(path)
        # Opening one of these would make OneDrive download it.
        if getattr(info, "st_file_attributes", 0) & CLOUD_ONLY:
            raise ReadError("cloud_only")
        if row["ext"] in BINARY and info.st_size > BINARY[row["ext"]] * 1024 * 1024:
            raise ReadError("too_large")
        with open(path, "rb") as stream:
            data = stream.read() if row["ext"] in BINARY else stream.read(PLAIN_BYTES)
        return self.reader.read(row["ext"], data, row["ext"] not in BINARY and info.st_size > len(data))

    def _store(self, row, parts: list, code: str | None, partial: bool) -> None:
        with self._connect() as db:
            if not db.execute("SELECT 1 FROM file WHERE id=?", (row["id"],)).fetchone():
                return
            text = None
            if parts:
                digest = blake2b("\n".join(body for body, _ in parts).encode("utf-8", "replace"), digest_size=16).hexdigest()
                known = db.execute("SELECT id FROM text WHERE hash=?", (digest,)).fetchone()
                if known:
                    text = known["id"]
                else:
                    text = db.execute("INSERT INTO text(hash,partial) VALUES(?,?)", (digest, partial)).lastrowid
                    for body, location in parts:
                        passage = db.execute("INSERT INTO passage(text,location) VALUES(?,?)",
                                             (text, json.dumps(location))).lastrowid
                        db.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (passage, body))
            db.execute("INSERT INTO reading VALUES(?,?,?,?,?) ON CONFLICT(file) DO UPDATE SET size=excluded.size,"
                       "modified=excluded.modified,text=excluded.text,code=excluded.code",
                       (row["id"], row["size"], row["modified"], text, code))

    def _updated(self, db, files) -> None:
        # OneDrive can bring a file to this computer without changing its size or date.
        db.executemany("DELETE FROM reading WHERE file=? AND code='cloud_only'", [(item,) for item in files])

    def _forget(self, db, files) -> None:
        super()._forget(db, files)
        db.executemany("DELETE FROM reading WHERE file=?", [(item,) for item in files])

    def _clean(self) -> bool:
        """Remove text that no listed file uses any more. Return whether there was any."""
        with self._connect() as db:
            rows = db.execute("SELECT id FROM text WHERE id NOT IN (SELECT text FROM reading WHERE text IS NOT NULL) "
                              "LIMIT 100").fetchall()
            for row in rows:
                db.execute("DELETE FROM words WHERE rowid IN (SELECT id FROM passage WHERE text=?)", (row["id"],))
                for table, column in (("passage", "text"), ("vector", "text"), ("text", "id")):
                    db.execute(f"DELETE FROM {table} WHERE {column}=?", (row["id"],))
        return bool(rows)

    def _erase(self) -> None:
        """The word indexes only mark removed entries. Rebuilding them drops the removed words as well."""
        for table in ("names", "words"):
            with self._connect() as db:
                db.execute(f"INSERT INTO {table}({table}) VALUES('optimize')")

    def _embed_next(self) -> bool:
        with self._connect() as db:
            rows = db.execute(
                "SELECT t.id,(SELECT f.id FROM reading r JOIN file f ON f.id=r.file WHERE r.text=t.id LIMIT 1) file "
                "FROM text t WHERE t.embedded=0 ORDER BY t.id LIMIT 4").fetchall()
            jobs = []
            for row in rows:
                source = db.execute("SELECT f.name,d.key FROM file f JOIN folder d ON d.id=f.folder WHERE f.id=?",
                                    (row["file"],)).fetchone()
                passages = db.execute("SELECT p.id,w.body FROM passage p JOIN words w ON w.rowid=p.id WHERE p.text=? "
                                      "ORDER BY p.id", (row["id"],)).fetchall()
                title = "" if source is None else os.path.splitext(source["name"])[0].replace("_", " ").replace("-", " ")
                start = "\n".join(passage["body"] for passage in passages[:3])[:GIST]
                jobs.append((row["id"], None, f"{title}\n{start}"))
                # A long document covers more than its first page.
                rest = passages[2:]
                if len(rest) > SECTIONS:
                    rest = [rest[len(rest) * step // SECTIONS] for step in range(SECTIONS)]
                jobs += [(row["id"], passage["id"], f"{title}\n{passage['body']}") for passage in rest]
        if not rows:
            self.vectors.refresh()
            self._meaning = "ready"
            return False
        try:
            vectors = []
            for begin in range(0, len(jobs), 8):
                if self._stop.is_set():
                    return False
                vectors += self.model.encode([job[2] for job in jobs[begin:begin + 8]], "search_document")
        except NotReady as error:
            self._meaning = str(error)
            self._retry = monotonic() + 15
            return False
        self._meaning = "working"
        with self._connect() as db:
            db.executemany("INSERT INTO vector(text,passage,data) VALUES(?,?,?)",
                           [(job[0], job[1], vector) for job, vector in zip(jobs, vectors)])
            db.executemany("UPDATE text SET embedded=1 WHERE id=?", [(row["id"],) for row in rows])
        return True

    def progress(self) -> dict:
        marks = ",".join("?" * len(READABLE))
        with self._connect() as db:
            total = db.execute(f"SELECT count(*) FROM file WHERE ext IN ({marks})", READABLE).fetchone()[0]
            read = db.execute(
                "SELECT count(*),count(r.text) FROM reading r JOIN file f ON f.id=r.file AND f.size=r.size "
                "AND f.modified=r.modified").fetchone()
            codes = {row[0]: row[1] for row in db.execute(
                "SELECT code,count(*) FROM reading WHERE code IS NOT NULL GROUP BY code")}
            texts, embedded = db.execute("SELECT count(*),coalesce(sum(embedded),0) FROM text").fetchone()
        return {"read": {"on": self.setting("read"), "done": read[0], "total": total, "searchable": read[1],
                         "now": self._now, "skipped": codes, "limited": self.reader.limited},
                "meaning": {"on": self.setting("meaning"), "state": self._meaning, "done": embedded, "total": texts,
                            "less_memory": self.model.floor < FLOOR, "free": self.model.memory(),
                            "needed": self.model.floor}}

    # Searching

    @staticmethod
    def _query(words: list[str], joiner: str) -> str:
        quoted = ['"' + word + '"' for word in words]
        # The last word may still be being typed.
        if len(words[-1]) >= 3:
            quoted[-1] += "*"
        return joiner.join(quoted)

    @staticmethod
    def _terms(query: str) -> list[str]:
        """Keep the words that say something. A joined term such as X-ray is matched as a phrase."""
        words = list(dict.fromkeys(TERM.findall(query)))[:16]
        return [word for word in words if word.casefold() not in COMMON and len(word) > 1] or words

    def _mentioned(self, db, query: str) -> list[tuple[int, int, float]]:
        """Return text, passage and the share of words found, best first."""
        terms = self._terms(query)
        if not terms:
            return []
        source = ("SELECT p.id,p.text FROM (SELECT rowid,rank FROM words WHERE words MATCH ? ORDER BY rank LIMIT 300) w "
                  "JOIN passage p ON p.id=w.rowid ORDER BY w.rank")
        found: dict[int, tuple[int, int, float]] = {}
        for row in db.execute(source, (self._query(terms, " AND "),)):
            found.setdefault(row["text"], (row["text"], row["id"], 1.0))
        if len(terms) > 1 and len(found) < 30:
            rows = db.execute(source, (self._query(terms, " OR "),)).fetchall()
            marks = ",".join("?" * len(rows))
            covered: dict[int, set[int]] = defaultdict(set)
            for number, term in enumerate(terms):
                last = number == len(terms) - 1
                for row in db.execute(f"SELECT rowid FROM words WHERE words MATCH ? AND rowid IN ({marks})",
                                      (self._query([term], "") if last else f'"{term}"', *(row["id"] for row in rows))):
                    covered[row["rowid"]].add(number)
            # A thick book has every word somewhere, so only words found together count.
            best: dict[int, int] = {}
            for row in rows:
                if row["text"] not in best or len(covered[row["id"]]) > len(covered[best[row["text"]]]):
                    best[row["text"]] = row["id"]
            for text in sorted(best, key=lambda item: -len(covered[best[item]])):
                found.setdefault(text, (text, best[text], len(covered[best[text]]) / len(terms) * .8))
        return list(found.values())[:150]

    def _similar(self, query: str) -> tuple[list[tuple[int, int | None, float]], str]:
        if not self.setting("meaning"):
            return [], "off"
        try:
            vector = self.model.encode([query], "search_query", 20)[0]
        except NotReady as error:
            return [], str(error)
        described = len(re.findall(r"\w+", query)) >= 3
        return self.vectors.search(vector, LEAST if described else LEAST_SHORT), "ready"

    def _files_of(self, db, texts: list[int], **filters) -> dict[int, list[sqlite3.Row]]:
        """List the files that hold each text, the most reachable copy first."""
        clauses, values = self._filters(**filters)
        order = " ".join(f"WHEN '{kind}' THEN {rank}" for rank, kind in enumerate(PRIORITY))
        found = defaultdict(list)
        for begin in range(0, len(texts), 400):
            part = texts[begin:begin + 400]
            for row in db.execute(
                    f"SELECT f.*,d.path,r.text FROM reading r JOIN file f ON f.id=r.file JOIN folder d ON d.id=f.folder "
                    f"JOIN place p ON p.id=f.place WHERE r.text IN ({','.join('?' * len(part))})"
                    + "".join(f" AND {clause}" for clause in clauses)
                    + f" ORDER BY CASE p.kind {order} ELSE 9 END,length(d.path),f.id", (*part, *values)):
                found[row["text"]].append(row)
        return found

    def find(self, query: str, *, look: str = "all", meaning: bool = False, place: str | None = None,
             group: str | None = None, modified_from: datetime | None = None, offset: int = 0, limit: int = 30) -> dict:
        filters = {"place": place, "group": group, "modified_from": modified_from}
        similar, state = self._similar(query) if meaning else ([], "skipped")
        described = len(re.findall(r"\w+", query)) >= 3
        with self._connect() as db:
            _, named = self._named(db, query, 100, **filters) if look != "contents" else ({}, [])
            mentioned = self._mentioned(db, query)
            holders = self._files_of(db, list({item[0] for item in (*mentioned, *similar)}), **filters)
            score: dict[int, float] = defaultdict(float)
            rows, why, passages, copies = {}, defaultdict(list), {}, {}

            def add(row, points, reason):
                score[row["id"]] += points
                rows.setdefault(row["id"], row)
                why[row["id"]].append(reason)

            def add_text(text, passage, points, reason):
                files = holders.get(text)
                if files:
                    # A copy that already matched by name keeps the text match with it.
                    row = next((item for item in files if item["id"] in rows), files[0])
                    add(row, points, reason)
                    copies[row["id"]] = len(files) - 1
                    if passage is None:
                        passage = db.execute("SELECT min(id) FROM passage WHERE text=?", (text,)).fetchone()[0]
                    passages.setdefault(row["id"], passage)

            for rank, row in enumerate(named):
                # People look for documents and media far more often than for source files.
                weight = (3.0, 1.6, 1.3, .9)[row["tier"]] * (1 if row["ext"] in EVERYDAY else .4)
                add(row, weight / (12 + rank), "name")
            for rank, (text, passage, share) in enumerate(mentioned):
                add_text(text, passage, 1.3 * share ** 2 / (12 + rank), "words")
            for rank, (text, passage, _) in enumerate(similar):
                add_text(text, passage, (1.2 if described else .6) / (12 + rank), "meaning")
            order = sorted(score, key=lambda item: (-score[item], -rows[item]["modified"], item))
            shown = order[offset:offset + limit]
            items = []
            for identity in shown:
                item = self._file(rows[identity]) | {"why": why[identity], "copies": copies.get(identity, 0), "passage": None}
                if identity in passages:
                    item["passage"] = self._passage(db, passages[identity], query)
                items.append(item)
            folders = [] if offset or look == "contents" or group or modified_from else self._folders(db, query, place)
            # Only for a finished search, because a word that is still being typed always looks misspelled.
            suggestion = suggest(db, query, COMMON) if meaning and not offset else None
            counts: dict[str, int] = defaultdict(int)
            for identity in order:
                counts[rows[identity]["place"]] += 1
        return {"total": len(order), "places": counts, "items": items, "folders": folders, "meaning": state,
                "suggestion": suggestion,
                "next": offset + limit if len(order) > offset + limit else None}

    def _passage(self, db, passage: int, query: str) -> dict:
        location = json.loads(db.execute("SELECT location FROM passage WHERE id=?", (passage,)).fetchone()[0])
        words = self._terms(query)
        row = db.execute(
            f"SELECT snippet(words,0,'{OPEN}','{CLOSE}','…',40) FROM words WHERE words MATCH ? AND rowid=?",
            (self._query(words, " OR "), passage)).fetchone() if words else None
        if row is None:
            body = db.execute("SELECT body FROM words WHERE rowid=?", (passage,)).fetchone()[0]
            row = (body if len(body) < 260 else body[:260].rsplit(" ", 1)[0] + "…",)
        text, ranges = marked(row[0])
        if "row_start" not in location:
            # Lines of a PDF break where the page did, which says nothing here.
            text = text.replace("\n", " ")
        return {"text": text, "highlights": ranges, "location": location}
