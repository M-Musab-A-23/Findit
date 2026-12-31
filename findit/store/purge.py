"""Purge revoked unpublished revisions. Published snapshots must drain first."""

from collections import Counter
import re
import stat
from uuid import UUID

from findit.config import checked_path
from findit.store.catalog import Catalog


HASH = re.compile("[0-9a-f]{64}")


def purge_unpublished(catalog: Catalog, runtime, cid: str, did: str) -> int:
    if str(UUID(cid)) != cid or str(UUID(did)) != did:
        raise ValueError("Invalid opaque identifier")
    with catalog.write() as conn:
        revoked = conn.execute(
            "SELECT 1 FROM revocation WHERE cid=? AND did=? AND purge_status='pending'", (cid, did)
        ).fetchone()
        if not revoked:
            return 0
        if conn.execute("SELECT 1 FROM member WHERE cid=? AND did=? LIMIT 1", (cid, did)).fetchone():
            raise RuntimeError("Drain and retire referenced generations before purge")
        conn.execute("UPDATE document SET current_version=NULL,status='revoked' WHERE cid=? AND did=?", (cid, did))
        hashes = Counter(row[0] for row in conn.execute("SELECT raw_hash FROM revision WHERE cid=? AND did=?", (cid, did)))
        conn.execute("DELETE FROM chunk WHERE did=?", (did,))
        conn.execute("DELETE FROM block WHERE did=?", (did,))
        conn.execute("DELETE FROM revision WHERE cid=? AND did=?", (cid, did))
        for digest, count in hashes.items():
            conn.execute("UPDATE blob SET refs=refs-? WHERE cid=? AND raw_hash=?", (count, cid, digest))
    # Keep zero-reference catalog entries until physical removal succeeds.
    # A crash after unlink can be retried because missing_ok is safe here.
    with catalog.write() as conn:
        removed = _remove_unreferenced(conn, runtime, cid)
        conn.execute("UPDATE revocation SET purge_status='purged' WHERE cid=? AND did=?", (cid, did))
    return removed


def purge_superseded(catalog: Catalog, runtime) -> int:
    """Delete replaced revisions once no kept index version refers to them."""
    query = (
        "SELECT r.cid,r.did,r.version,r.raw_hash FROM revision r JOIN document d ON d.did=r.did "
        "WHERE d.current_version IS NOT NULL AND r.version<d.current_version "
        "AND NOT EXISTS (SELECT 1 FROM member m WHERE m.did=r.did AND m.version=r.version)"
    )
    with catalog.read() as conn:
        if conn.execute(query + " LIMIT 1").fetchone() is None:
            return 0
    with catalog.write() as conn:
        rows = conn.execute(query).fetchall()
        for cid, did, version, digest in rows:
            conn.execute("DELETE FROM chunk WHERE did=? AND version=?", (did, version))
            conn.execute("DELETE FROM block WHERE did=? AND version=?", (did, version))
            conn.execute("DELETE FROM revision WHERE did=? AND version=?", (did, version))
            conn.execute("UPDATE blob SET refs=refs-1 WHERE cid=? AND raw_hash=?", (cid, digest))
        for cid in {row[0] for row in rows}:
            _remove_unreferenced(conn, runtime, cid)
    return len(rows)


def _remove_unreferenced(conn, runtime, cid: str) -> int:
    directory = checked_path(runtime / "blobs" / cid)
    removed = 0
    rows = conn.execute("SELECT raw_hash,relative_object_key FROM blob WHERE cid=? AND refs=0", (cid,)).fetchall()
    for row in rows:
        digest, key = row
        if not HASH.fullmatch(digest) or key != f"blobs/{cid}/{digest}":
            raise RuntimeError("Invalid blob key")
        path = directory / digest
        try:
            info = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(info.st_mode) or (
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise RuntimeError("Unsafe blob type")
            path.unlink()
            removed += 1
        conn.execute("DELETE FROM blob WHERE cid=? AND raw_hash=? AND refs=0", (cid, digest))
    return removed
