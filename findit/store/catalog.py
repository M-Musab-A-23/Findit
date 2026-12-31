"""Open the versioned SQLite catalog with explicit transaction ownership."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4, uuid5


NAMESPACE = UUID("42763332-e8a4-482f-b651-241e447b72b1")
SCHEMA = 1
MIGRATION = Path(__file__).with_name("migrations") / "001.sql"


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def derived_id(parts: list) -> str:
    return str(uuid5(NAMESPACE, canonical(parts)))


def document_id(cid: str, sid: str) -> str:
    return derived_id([cid, sid])


class Catalog:
    def __init__(self, path: Path):
        self.path = path

    def _open(self, readonly: bool = False) -> sqlite3.Connection:
        connection = sqlite3.connect(
            f"{self.path.absolute().as_uri()}?mode=ro" if readonly else self.path,
            uri=readonly, timeout=2, isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("PRAGMA busy_timeout = 2000")
        if not readonly:
            connection.execute("PRAGMA synchronous = FULL")
        return connection

    def initialize(self) -> None:
        sql = MIGRATION.read_bytes()
        checksum = sha256(sql).hexdigest()
        with closing(self._open()) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                connection.execute("PRAGMA journal_mode = WAL")
                try:
                    connection.executescript("BEGIN IMMEDIATE;\n" + sql.decode("utf-8"))
                    connection.execute("INSERT INTO migration VALUES (?, ?)", (SCHEMA, checksum))
                    connection.execute(f"PRAGMA user_version = {SCHEMA}")
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
            elif version != SCHEMA:
                raise RuntimeError(f"Unsupported catalog schema {version}")
            else:
                row = connection.execute("SELECT checksum FROM migration WHERE version = ?", (version,)).fetchone()
                if row is None or row[0] != checksum:
                    raise RuntimeError("Catalog migration checksum mismatch")

    @contextmanager
    def read(self):
        with closing(self._open(readonly=True)) as connection:
            connection.execute("BEGIN")
            yield connection

    @contextmanager
    def write(self):
        with closing(self._open()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def create_collection(self, owner: str, name: str, types: list[str]) -> str:
        name = name.strip()
        allowed = {"txt", "md", "csv", "html", "pdf", "docx"}
        if not owner or not 1 <= len(name) <= 80 or not types or not set(types) <= allowed:
            raise ValueError("Invalid collection fields")
        cid = str(uuid4())
        now = stamp()
        with self.write() as connection:
            connection.execute(
                "INSERT INTO collection(cid,owner,name,allowed_types,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                (cid, owner, name, canonical(sorted(set(types))), now, now),
            )
        return cid

    def list_collections(self, owner: str) -> list[dict]:
        with self.read() as connection:
            rows = connection.execute(
                "SELECT cid,name,visibility,allowed_types,state,active_gid,epoch,updated_at FROM collection "
                "WHERE owner=? AND state='active' ORDER BY name,cid", (owner,),
            )
            return [dict(row) | {"allowed_types": json.loads(row["allowed_types"])} for row in rows]

    def backup(self, target: Path) -> None:
        """Copy to a newly reserved file inside the trusted runtime."""
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(self._open(readonly=True)) as source, closing(sqlite3.connect(target)) as destination:
            source.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup integrity check failed")

    def validate_restore(self, candidate: Path) -> None:
        """Inspect an isolated candidate without modifying either catalog."""
        draft = Catalog(candidate)
        with self.read() as active, draft.read() as copy:
            if copy.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                raise ValueError("Backup schema mismatch")
            checksum = sha256(MIGRATION.read_bytes()).hexdigest()
            rows = copy.execute("SELECT version, checksum FROM migration").fetchall()
            if [tuple(row) for row in rows] != [(SCHEMA, checksum)]:
                raise ValueError("Backup migration mismatch")
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or copy.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Backup integrity check failed")
            statement = "SELECT cid,epoch,did,version_cutoff FROM revocation"
            required = {tuple(row) for row in active.execute(statement)}
            if not required <= {tuple(row) for row in copy.execute(statement)}:
                raise ValueError("Backup would lose current revocations")
