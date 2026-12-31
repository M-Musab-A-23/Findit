"""Recover orphan generation files and purge retired snapshots containing revocations."""

import json
from pathlib import Path
import re
import stat

from findit.config import checked_path
from findit.index.generations import Generations
from findit.store.purge import purge_unpublished


GENERATION = re.compile(r"^(?:\.staging-)?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
RUN = re.compile(r"^[0-9a-f]{32}\.run$")


def remove_generation(path: Path):
    checked_path(path)
    if not path.exists():
        return
    if not GENERATION.fullmatch(path.name):
        raise ValueError("Unknown generation directory")
    entries = list(path.iterdir())
    for child in entries:
        info = child.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Unexpected generation child")
        if child.name not in {"manifest.json", "index.sqlite3", "index.sqlite3-journal", "vectors.f32", "vector_manifest.json"} and not RUN.fullmatch(child.name):
            raise ValueError("Unexpected generation child")
    for child in entries:
        child.unlink()
    path.rmdir()


def recover_orphans(service: Generations) -> int:
    root = checked_path(service.settings.runtime / "generations")
    if not root.exists():
        return 0
    with service.leases.lock, service.catalog.read() as conn:
        committed = {(row["cid"],row["gid"]) for row in conn.execute("SELECT cid,gid FROM generation")}
        collections = {row["cid"] for row in conn.execute("SELECT cid FROM collection")}
        count = 0
        for cid in collections:
            directory = checked_path(root / cid)
            if not directory.exists():
                continue
            for child in directory.iterdir():
                if GENERATION.fullmatch(child.name) and (cid, child.name) not in committed:
                    remove_generation(child)
                    count += 1
    return count


def purge_revoked(service: Generations) -> int:
    catalog = service.catalog
    cleans = []
    with service.leases.lock, catalog.write() as conn:
        cases = conn.execute(
            "SELECT DISTINCT cid,did FROM revocation WHERE purge_status='pending' AND did<>''"
        ).fetchall()
        for cid, did in cases:
            refs = conn.execute(
                "SELECT m.gid,g.state FROM member m JOIN generation g ON (g.cid,g.gid)=(m.cid,m.gid) "
                "WHERE m.cid=? AND m.did=?", (cid,did),
            ).fetchall()
            if any(state == "active" or service.leases.referenced(cid,gid) for gid,state in refs):
                continue
            try:
                for gid,_ in refs:
                    remove_generation(service._directory(cid) / gid)
                    service._readers.pop((cid,gid), None)
                    conn.execute("DELETE FROM member WHERE cid=? AND gid=?", (cid,gid))
                    conn.execute("UPDATE generation SET state='bad' WHERE cid=? AND gid=?", (cid,gid))
            except OSError:
                continue
            cleans.append((cid,did))
    for cid,did in cleans:
        purge_unpublished(catalog, service.settings.runtime, cid, did)
    return len(cleans)


def prune_retired(service: Generations, keep: int = 1) -> int:
    """Delete superseded index versions, keeping the newest few of each collection."""
    query = (
        "SELECT cid,gid FROM (SELECT cid,gid,row_number() OVER (PARTITION BY cid ORDER BY created_at DESC,gid) AS age "
        "FROM generation WHERE state='retired') WHERE age>?"
    )
    with service.catalog.read() as conn:
        if conn.execute(query, (keep,)).fetchone() is None:
            return 0
    count = 0
    with service.leases.lock, service.catalog.write() as conn:
        for cid, gid in conn.execute(query, (keep,)).fetchall():
            if service.leases.referenced(cid, gid):
                continue
            try:
                remove_generation(service._directory(cid) / gid)
            except OSError:
                continue
            service._readers.pop((cid,gid), None)
            conn.execute("DELETE FROM member WHERE cid=? AND gid=?", (cid,gid))
            conn.execute("UPDATE generation SET state='bad' WHERE cid=? AND gid=?", (cid,gid))
            count += 1
    return count
