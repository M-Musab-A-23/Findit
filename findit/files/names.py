"""A private index of the files on this computer, kept apart from the document catalog.

Looking through a drawer only lists folders. The text of documents is read later by contents.py.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import blake2b
import os
from pathlib import Path
import sqlite3
import stat
from threading import Event, Lock, Thread
from time import time
import unicodedata

from findit.files.places import Place, detect, make


VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS place(
  id TEXT PRIMARY KEY, label TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL, position INTEGER NOT NULL,
  hidden INTEGER NOT NULL DEFAULT 0, custom INTEGER NOT NULL DEFAULT 0, files INTEGER NOT NULL DEFAULT 0,
  unread INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'waiting', scanned_at TEXT);
CREATE TABLE IF NOT EXISTS folder(
  id INTEGER PRIMARY KEY, place TEXT NOT NULL, parent INTEGER, name TEXT NOT NULL, path TEXT NOT NULL,
  key TEXT NOT NULL, scan INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS file(
  id INTEGER PRIMARY KEY, place TEXT NOT NULL, folder INTEGER NOT NULL, name TEXT NOT NULL, key TEXT NOT NULL,
  ext TEXT NOT NULL, size INTEGER NOT NULL, modified INTEGER NOT NULL, cloud INTEGER NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS names USING fts5(key, tokenize='trigram');
CREATE INDEX IF NOT EXISTS folder_parent ON folder(parent);
CREATE INDEX IF NOT EXISTS folder_place ON folder(place);
CREATE INDEX IF NOT EXISTS file_folder ON file(folder, key);
CREATE INDEX IF NOT EXISTS file_recent ON file(place, modified);
CREATE INDEX IF NOT EXISTS file_type ON file(ext, modified);
CREATE TABLE IF NOT EXISTS setting(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Skipped only directly under a drive, where these names belong to Windows or installed programs.
SYSTEM_ROOTS = {
    "windows", "windows.old", "windows11", "program files", "program files (x86)", "programfilesfolder", "programdata",
    "recovery", "perflogs", "system volume information", "windowsapps", "wpsystem", "esd", "inetpub", "intel", "swsetup",
    "system.sav", "onedrivetemp", "xboxgames", "tmp", "mingw", "config.msi", "msocache",
}
CLUTTER = {"appdata", "node_modules", "__pycache__", "venv", "site-packages", "steamapps", "bower_components",
           "_internal"}  # the last holds the parts of a packaged Python app
# Folders that Unity writes itself, beside Assets and ProjectSettings.
UNITY = {"library", "temp", "logs", "obj", "usersettings"}
UNITY_ROOT = {"assets", "projectsettings"}
SKIPPED_TYPES = {"meta", "pyc", "pdb"}
SECRET_TYPES = {"pem", "key", "pfx", "p12", "ppk", "kdbx", "jks", "keystore"}
SECRET_NAMES = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
# Opening one of these would run it. They can still be shown in their folder.
RUNNABLE = set(
    "appref-ms application bat chm cmd com cpl dll exe gadget hta inf jar js jse lnk msc msi msix msp pif ps1 psm1 py "
    "pyw reg scf scr settingcontent-ms sh sys url vb vbe vbs ws wsf wsh xll appx iso img vhd vhdx".split())
GROUPS = {
    "documents": "pdf doc docx odt rtf txt md tex epub xls xlsx ods csv ppt pptx odp html htm one".split(),
    "pictures": "jpg jpeg png gif webp bmp svg heic tif tiff ico psd ai raw".split(),
    "video": "mp4 mkv mov avi webm wmv m4v flv".split(),
    "audio": "mp3 wav m4a flac ogg aac wma opus".split(),
    "code": "py js ts tsx jsx java c cpp h hpp cs go rs rb php sql ipynb css scss json yaml yml toml xml sh ps1 kt".split(),
    "archives": "zip rar 7z tar gz bz2 xz iso".split(),
}
BATCH = 1000
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # offline, or downloaded when opened
RESCAN_AFTER = 3600


class Unavailable(LookupError):
    """The requested place, folder or file is no longer known or present."""


def fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def identify(path: str) -> int:
    digest = blake2b(os.path.normcase(path).encode("utf-8", "surrogatepass"), digest_size=8).digest()
    return int.from_bytes(digest) >> 1


def extension(name: str) -> str:
    return os.path.splitext(name)[1][1:].casefold()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(name: str) -> bool:
    """SQLite and JSON need valid Unicode; broken names are counted as unread instead."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _concealed(info: os.stat_result) -> bool:
    flags = getattr(info, "st_file_attributes", 0)
    return bool(flags & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _open_on_desktop(path: str, reveal: bool) -> None:
    if os.name != "nt":
        raise OSError("Opening files needs Windows")
    if reveal:
        import subprocess
        # Explorer parses its own command line. A Windows path cannot contain a quote.
        explorer = os.path.join(os.environ["SystemRoot"], "explorer.exe")
        subprocess.Popen(f'"{explorer}" /select,"{path}"', close_fds=True)
    else:
        os.startfile(path)


class _Hidden(Exception):
    """The drawer was hidden while it was being looked through."""


class LocalFiles:
    def __init__(self, database: Path, *, locate=detect, opener=_open_on_desktop):
        self.database = database
        self.locate = locate
        self.opener = opener
        self._lock = Lock()
        self._stop = Event()
        self._thread: Thread | None = None
        self._running = self._again = False

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA temp_store=MEMORY")
        # Overwrites removed names and text instead of leaving them in unused parts of the file.
        connection.execute("PRAGMA secure_delete=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def start(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, VERSION) or (
                    db.execute("SELECT 1 FROM pragma_table_info('file') WHERE name='scan'").fetchone()):
                db.executescript("DROP TABLE IF EXISTS file; DROP TABLE IF EXISTS folder;")
                db.execute("UPDATE place SET scanned_at=NULL,files=0")
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("UPDATE place SET state='waiting' WHERE state='reading'")
            # The first look needs a person to ask for it. Later starts only refresh a stale list.
            self._prepare(db)
            approved = db.execute("SELECT min(coalesce(scanned_at,'')) FROM place WHERE hidden=0").fetchone()[0]
        if approved is not None and (not approved or
                                     time() - datetime.fromisoformat(approved).timestamp() > RESCAN_AFTER):
            self.scan()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    @property
    def scanning(self) -> bool:
        return self._running

    def scan(self) -> bool:
        """Start one background pass over every visible place."""
        with self._lock:
            if self.scanning or self._stop.is_set():
                return False
            self._register(self.locate())
            self._running, self._again = True, False
            self._thread = Thread(target=self._scan_all, name="findit-names", daemon=True)
            self._thread.start()
            return True

    def _look(self) -> None:
        """Look through a changed set of drawers now, or right after the pass that is running."""
        with self._lock:
            if self._running:
                self._again = True
                return
        self.scan()

    def wait(self) -> None:
        if self._thread is not None:
            self._thread.join()

    def _register(self, places: list[Place]) -> None:
        with self._connect() as db:
            for position, place in enumerate(places):
                db.execute(
                    "INSERT INTO place(id,label,path,kind,position) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET label=excluded.label,position=excluded.position",
                    (place.id, place.label, place.path, place.kind, position))
            db.execute("UPDATE place SET state='waiting' WHERE hidden=0")

    def _scan_all(self) -> None:
        while True:
            try:
                self._pass()
            except (OSError, sqlite3.Error):
                pass
            with self._lock:
                if not self._again or self._stop.is_set():
                    self._running = False
                    return
                self._again = False

    def _pass(self) -> None:
        with self._connect() as db:
            places = db.execute("SELECT * FROM place ORDER BY kind='drive',position").fetchall()
        # Each place owns its own folder, so a drive leaves out Desktop, OneDrive and the rest.
        roots = {os.path.normcase(place["path"]) for place in places}
        for place in places:
            if self._stop.is_set():
                return
            if place["hidden"]:
                continue
            try:
                self._scan(place, roots)
            except _Hidden:
                self._finish(place["id"], "ready")
            except (OSError, sqlite3.Error):
                self._finish(place["id"], "failed")

    @staticmethod
    def _claim(db: sqlite3.Connection, place: str) -> None:
        """Take the write lock and make sure a person has not hidden this drawer since the pass began."""
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT hidden FROM place WHERE id=?", (place,)).fetchone()[0]:
            raise _Hidden

    def _finish(self, place: str, state: str) -> None:
        try:
            with self._connect() as db:
                db.execute("UPDATE place SET state=? WHERE id=?", (state, place))
        except sqlite3.Error:
            pass

    def _prepare(self, db: sqlite3.Connection) -> None:
        """Let a subclass add its own tables."""

    def _scan(self, place: sqlite3.Row, roots: set[str]) -> None:
        root = place["path"]
        if not os.path.isdir(root):
            return self._finish(place["id"], "missing")
        scan, unread, total = int(time() * 1000), 0, 0
        drive = place["kind"] == "drive"
        folders: list[tuple] = []
        listings: list[tuple[int, dict]] = []
        self._finish(place["id"], "reading")

        def flush():
            """Write only what changed, so a repeated look is quick and keeps the text already read."""
            with self._connect() as db:
                self._claim(db, place["id"])
                db.executemany(
                    "INSERT INTO folder VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET place=excluded.place,"
                    "parent=excluded.parent,name=excluded.name,path=excluded.path,key=excluded.key,scan=excluded.scan",
                    folders)
                for folder, found in listings:
                    known = {row[0]: row[1:] for row in db.execute(
                        "SELECT id,name,size,modified,cloud,place FROM file WHERE folder=?", (folder,))}
                    self._forget(db, [item for item in known if item not in found])
                    changed = [(item, *found[item]) for item in found
                               if known.get(item) != (found[item][2], *found[item][5:8], place["id"])]
                    db.executemany(
                        "INSERT INTO file VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET place=excluded.place,"
                        "folder=excluded.folder,name=excluded.name,key=excluded.key,ext=excluded.ext,size=excluded.size,"
                        "modified=excluded.modified,cloud=excluded.cloud", changed)
                    self._updated(db, [row[0] for row in changed])
                    renamed = [(row[0], row[4]) for row in changed
                               if row[0] not in known or known[row[0]][0] != row[3]]
                    db.executemany("DELETE FROM names WHERE rowid=?", [row[:1] for row in renamed])
                    db.executemany("INSERT INTO names(rowid,key) VALUES(?,?)", renamed)
                db.execute("UPDATE place SET files=max(files,?) WHERE id=?", (total, place["id"]))
            folders.clear()
            listings.clear()

        pending = [(root, None, place["label"])]
        waiting = 0
        while pending:
            if self._stop.is_set():
                return
            path, parent, trail = pending.pop()
            identity = identify(path)
            entries, complete = [], True
            try:
                with os.scandir(path) as listing:
                    while (entry := next(listing, None)) is not None:
                        entries.append(entry)
            except OSError:
                unread += 1
                complete = False
                if parent is None and not entries:
                    return self._finish(place["id"], "failed")
                if not entries:
                    continue
            folders.append((identity, place["id"], parent, place["label"] if parent is None else os.path.basename(path),
                            path, fold(trail), scan))
            unity = UNITY_ROOT <= {entry.name.casefold() for entry in entries}
            found = {}
            for entry in entries:
                name = entry.name
                lowered = name.casefold()
                if name.startswith((".", "$", "~$")):
                    continue
                if not _clean(name):
                    unread += 1
                    continue
                try:
                    # A junction or link would list the same files twice. OneDrive folders are neither.
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if _concealed(info):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if (lowered in CLUTTER or unity and lowered in UNITY
                                or drive and parent is None and lowered in SYSTEM_ROOTS
                                or os.path.normcase(entry.path) in roots):
                            continue
                        pending.append((entry.path, identity, f"{trail} {name}"))
                        continue
                except OSError:
                    unread += 1
                    complete = False
                    continue
                kind = extension(name)
                if (not stat.S_ISREG(info.st_mode) or kind in SECRET_TYPES or kind in SKIPPED_TYPES
                        or lowered in SECRET_NAMES):
                    continue
                cloud = bool(getattr(info, "st_file_attributes", 0) & CLOUD_ONLY)
                found[identify(entry.path)] = (place["id"], identity, name, fold(name), kind, info.st_size,
                                               int(info.st_mtime), int(cloud))
            total += len(found)
            waiting += len(found) + 1
            if complete:
                listings.append((identity, found))
            if waiting >= BATCH:
                flush()
                waiting = 0
        flush()
        with self._connect() as db:
            self._claim(db, place["id"])
            gone = [row[0] for row in db.execute(
                "SELECT f.id FROM file f LEFT JOIN folder d ON d.id=f.folder WHERE f.place=? AND (d.id IS NULL OR "
                "d.place=f.place AND d.scan<>?)", (place["id"], scan))]
            self._forget(db, gone)
            db.execute("DELETE FROM folder WHERE place=? AND scan<>?", (place["id"], scan))
            db.execute("UPDATE place SET files=?,unread=?,state='ready',scanned_at=? WHERE id=?",
                       (total, unread, _now(), place["id"]))

    def _updated(self, db: sqlite3.Connection, files: list[int]) -> None:
        """Let a subclass react to files whose details changed."""

    def _forget(self, db: sqlite3.Connection, files: list[int]) -> None:
        rows = [(item,) for item in files]
        db.executemany("DELETE FROM names WHERE rowid=?", rows)
        db.executemany("DELETE FROM file WHERE id=?", rows)

    # Places

    def places(self) -> dict:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM place ORDER BY position,label").fetchall()
        items = [{key: row[key] for key in ("id", "label", "path", "kind", "files", "unread", "state", "scanned_at")}
                 | {"hidden": bool(row["hidden"]), "custom": bool(row["custom"])} for row in rows]
        return {"state": "reading" if self.scanning else "ready" if items else "new", "items": items}

    def add(self, path: str) -> dict:
        """Give one existing folder its own drawer."""
        path = path.strip().strip('"')
        if not os.path.isabs(path) or path.startswith(("\\\\", "//")) or not _clean(path) or not os.path.isdir(path):
            raise Unavailable("folder")
        place = make(os.path.basename(os.path.normpath(path)) or path, path, "folder")
        with self._connect() as db:
            position = db.execute("SELECT coalesce(max(position),0)+1 FROM place").fetchone()[0]
            db.execute("INSERT INTO place(id,label,path,kind,position,custom) VALUES(?,?,?,?,?,1) "
                       "ON CONFLICT(id) DO UPDATE SET hidden=0", (place.id, place.label, place.path, place.kind, position))
        self._look()
        return {"id": place.id}

    def hide(self, place: str, hidden: bool) -> None:
        with self._connect() as db:
            if not db.execute("UPDATE place SET hidden=? WHERE id=?", (hidden, place)).rowcount:
                raise Unavailable("place")
            if hidden:
                self._forget(db, [row[0] for row in db.execute("SELECT id FROM file WHERE place=?", (place,))])
                db.execute("DELETE FROM folder WHERE place=?", (place,))
                db.execute("UPDATE place SET files=0,scanned_at=NULL WHERE id=?", (place,))
        if not hidden:
            self._look()

    # Reading the index

    @staticmethod
    def _file(row: sqlite3.Row) -> dict:
        return {"id": str(row["id"]), "name": row["name"], "ext": row["ext"], "size": row["size"],
                "modified": datetime.fromtimestamp(max(0, row["modified"]), timezone.utc).isoformat(),
                "place": row["place"], "folder": row["path"], "can_open": row["ext"] not in RUNNABLE}

    def entries(self, place: str, folder: int | None, offset: int, limit: int) -> dict:
        with self._connect() as db:
            here = db.execute("SELECT * FROM folder WHERE place=? AND " + ("id=?" if folder else "parent IS NULL"),
                              (place, folder) if folder else (place,)).fetchone()
            if here is None:
                raise Unavailable("folder")
            trail, step = [], here
            while step is not None:
                trail.insert(0, {"id": str(step["id"]), "name": step["name"]})
                step = db.execute("SELECT * FROM folder WHERE id=?", (step["parent"],)).fetchone() if step["parent"] else None
            folders = [] if offset else db.execute(
                "SELECT id,name FROM folder WHERE parent=? ORDER BY key LIMIT 500", (here["id"],)).fetchall()
            files = db.execute("SELECT f.*,d.path FROM file f JOIN folder d ON d.id=f.folder WHERE f.folder=? "
                               "ORDER BY f.key LIMIT ? OFFSET ?", (here["id"], limit + 1, offset)).fetchall()
            count = db.execute("SELECT count(*) FROM file WHERE folder=?", (here["id"],)).fetchone()[0]
        return {"trail": trail, "path": here["path"], "count": count,
                "folders": [{"id": str(row["id"]), "name": row["name"]} for row in folders],
                "files": [self._file(row) for row in files[:limit]],
                "next": offset + limit if len(files) > limit else None}

    def recent(self, place: str, limit: int) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("SELECT f.*,d.path FROM file f JOIN folder d ON d.id=f.folder WHERE f.place=? "
                              "ORDER BY f.modified DESC LIMIT ?", (place, limit)).fetchall()
        return [self._file(row) for row in rows]

    @staticmethod
    def _filters(place: str | None, group: str | None, modified_from: datetime | None) -> tuple[list[str], list]:
        clauses, values = [], []
        if place:
            clauses.append("f.place=?")
            values.append(place)
        if group:
            clauses.append(f"f.ext IN ({','.join('?' * len(GROUPS[group]))})")
            values += GROUPS[group]
        if modified_from:
            clauses.append("f.modified>=?")
            values.append(int(modified_from.timestamp()))
        return clauses, values

    @staticmethod
    def _words(query: str) -> tuple[str, list[str]]:
        whole = " ".join(fold(query).split())
        return whole, list(dict.fromkeys(whole.split()))[:8]

    def _named(self, db, query: str, limit: int, **filters) -> tuple[dict[str, int], list[sqlite3.Row]]:
        """Every word must be in the name or its folders, and at least one must be in the name."""
        whole, words = self._words(query)
        if not words:
            return {}, []
        clauses, values = self._filters(**filters)
        if min(map(len, words)) >= 3:
            # The trigram index answers words of three letters or more without reading every name.
            source = "names n CROSS JOIN file f ON f.id=n.rowid"
            clauses.insert(0, "names MATCH ?")
            values.insert(0, " OR ".join('"' + word.replace('"', '""') + '"' for word in words))
        else:
            source = "file f"
            clauses.insert(0, "(" + " OR ".join("instr(f.key,?)" for _ in words) + ")")
            values[:0] = words
        if len(words) > 1:
            for word in words:
                clauses.append("(instr(f.key,?) OR instr(d.key,?))")
                values += [word, word]
        inside = "+".join("(instr(f.key,?)>0)" for _ in words)
        exact = whole.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ".%"
        db.execute("CREATE TEMP TABLE IF NOT EXISTS hit(id INTEGER PRIMARY KEY, place TEXT, tier INTEGER, "
                   "inside INTEGER, modified INTEGER)")
        db.execute("DELETE FROM hit")
        db.execute(
            f"INSERT INTO hit SELECT f.id,f.place,CASE WHEN f.key=? OR f.key LIKE ? ESCAPE '\\' THEN 0 "
            f"WHEN instr(f.key,?)=1 THEN 1 WHEN instr(f.key,?) THEN 2 ELSE 3 END,{inside},f.modified "
            f"FROM {source}" + (" CROSS JOIN folder d ON d.id=f.folder" if len(words) > 1 else "")
            + f" WHERE {' AND '.join(clauses)}", (whole, exact, whole, whole, *words, *values))
        counts = {row[0]: row[1] for row in db.execute("SELECT place,count(*) FROM hit GROUP BY place")}
        rows = db.execute("SELECT f.*,d.path,h.tier FROM (SELECT * FROM hit ORDER BY tier,inside DESC,modified DESC,id "
                          "LIMIT ?) h CROSS JOIN file f ON f.id=h.id CROSS JOIN folder d ON d.id=f.folder "
                          "ORDER BY h.tier,h.inside DESC,h.modified DESC,h.id", (limit,)).fetchall()
        return counts, rows

    def _folders(self, db, query: str, place: str | None) -> list[dict]:
        _, words = self._words(query)
        if not words:
            return []
        rows = db.execute("SELECT id,place,name,path FROM folder WHERE parent IS NOT NULL AND instr(key,?)"
                          + (" AND place=?" if place else "") + " ORDER BY length(key) LIMIT 200",
                          (words[-1], place) if place else (words[-1],)).fetchall()
        return [{"id": str(row["id"]), "place": row["place"], "name": row["name"], "path": row["path"]}
                for row in rows if all(word in fold(row["name"]) for word in words)][:4]

    def search(self, query: str, *, place: str | None = None, group: str | None = None,
               modified_from: datetime | None = None, offset: int = 0, limit: int = 30) -> dict:
        with self._connect() as db:
            counts, rows = self._named(db, query, offset + limit, place=place, group=group, modified_from=modified_from)
            folders = [] if offset or group or modified_from else self._folders(db, query, place)
        total = sum(counts.values())
        return {"total": total, "places": counts, "items": [self._file(row) for row in rows[offset:]],
                "folders": folders, "next": offset + limit if total > offset + limit else None}

    def open(self, identity: int, reveal: bool) -> None:
        with self._connect() as db:
            row = db.execute("SELECT f.name,f.ext,d.path FROM file f JOIN folder d ON d.id=f.folder WHERE f.id=?",
                             (identity,)).fetchone()
        path = os.path.join(row["path"], row["name"]) if row else ""
        if not row or not os.path.isfile(path) or os.path.islink(path):
            raise Unavailable("file")
        if not reveal and row["ext"] in RUNNABLE:
            raise PermissionError("runnable")
        self.opener(path, reveal)
