"""Remove private staging bytes after terminal jobs without crossing runtime boundaries."""

import json
from pathlib import Path
import stat

from findit.config import checked_path
from findit.ingest.intake import OPAQUE
from findit.store.catalog import Catalog


TERMINAL = ("succeeded", "partial", "failed", "cancelled")


def cleanup_terminal_stage(catalog: Catalog, runtime: Path, job_id: str) -> int:
    with catalog.read() as connection:
        row = connection.execute("SELECT state FROM job WHERE job_id=?", (job_id,)).fetchone()
        if row is None or row["state"] not in TERMINAL:
            return 0
        handles = [json.loads(row["source_handle"]) for row in connection.execute(
            "SELECT source_handle FROM job_item WHERE job_id=?", (job_id,),
        )]
    removed = 0
    directories = set()
    for handle in handles:
        if not (OPAQUE.fullmatch(handle["stage"]) and OPAQUE.fullmatch(handle["key"])):
            raise ValueError("Invalid stage handle")
        folder = checked_path(runtime / "staging" / handle["stage"])
        directories.add(folder)
        path = folder / handle["key"]
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Unsafe staging object")
        path.unlink()
        removed += 1
    for folder in directories:
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
    return removed


def cleanup_abandoned_stages(catalog: Catalog, runtime: Path) -> int:
    """Remove private copies that no waiting job needs. Call before accepting uploads."""
    root = checked_path(runtime / "staging")
    if not root.exists():
        return 0
    with catalog.read() as connection:
        needed = {json.loads(row["source_handle"])["stage"] for row in connection.execute(
            "SELECT i.source_handle FROM job_item i JOIN job j ON j.job_id=i.job_id WHERE j.state IN ('queued','running')",
        )}
    removed = 0
    for folder in root.iterdir():
        if not OPAQUE.fullmatch(folder.name) or folder.name in needed:
            continue
        checked_path(folder)
        for path in folder.iterdir():
            info = path.lstat()
            if not OPAQUE.fullmatch(path.name) or not stat.S_ISREG(info.st_mode) or (
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError("Unsafe staging object")
            path.unlink()
            removed += 1
        folder.rmdir()
    return removed
