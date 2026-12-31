"""Read an authorized immutable SQLite file and unpack positions."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from struct import unpack

from findit.index.manifest import verify


class Reader:
    def __init__(self, directory: Path):
        self.manifest = verify(directory)
        self.path = directory / "index.sqlite3"

    @contextmanager
    def open(self):
        db = sqlite3.connect(self.path.absolute().as_uri() + "?mode=ro&immutable=1", uri=True)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @staticmethod
    def positions(db, field: str, token: str):
        rows = db.execute(
            "SELECT p.ordinal,p.tf,p.positions FROM term t JOIN posting p ON p.term_id=t.term_id "
            "WHERE t.field=? AND t.token=? ORDER BY p.ordinal", (field, token),
        )
        for row in rows:
            yield row["ordinal"], unpack(f"<{row['tf']}I", row["positions"])

    @staticmethod
    def stats(db) -> tuple[int, int]:
        return tuple(db.execute("SELECT n,total_length FROM statistics").fetchone())
