"""Persist parsed fixture revisions for the searchable generation builder."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable
from uuid import uuid4

from findit.config import checked_path
from findit.ingest.chunk import iter_chunks
from findit.ingest.normalize import compact_spans, language_hint, normalize
from findit.ingest.worker import MEDIA_TYPES, parse_fixture
from findit.store.catalog import Catalog, canonical, derived_id, document_id, stamp


@dataclass(frozen=True, slots=True)
class StagedRevision:
    did: str
    version: int
    representative: str
    content_hash: str


def _store_copy(root: Path, cid: str, digest: str, payload: bytes) -> None:
    parent = checked_path(root / "blobs" / cid)
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = parent / digest
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if path.is_symlink() or path.stat().st_size != len(payload) or sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Blob integrity check failed")


def stage_fixture(catalog: Catalog, runtime: Path, owner: str, cid: str,
                  source_key: str, extension: str, payload: bytes) -> StagedRevision:
    """Parse a known local synthetic file. This function has no HTTP route."""
    blocks, warnings = parse_fixture(extension, payload)
    return stage_parsed(catalog, runtime, owner, cid, source_key, extension, payload, blocks,
                        warnings, source_kind="fixture", rights_basis="synthetic", evidence="E1",
                        sid=derived_id([cid, source_key]))


def stage_parsed(catalog: Catalog, runtime: Path, owner: str, cid: str,
                 source_key: str, extension: str, payload: bytes, blocks, warnings, *,
                 source_kind: str, rights_basis: str, evidence: str, sid: str | None = None,
                 guard: Callable | None = None, on_staged: Callable | None = None) -> StagedRevision:
    """Persist a vetted parser result without exposing it to search readers."""
    normalized = [normalize(block) for block in blocks]
    content = "\n".join(block.text for block in normalized)
    raw_hash = sha256(payload).hexdigest()
    normal_hash = sha256(content.encode()).hexdigest()
    sid = sid or str(uuid4())
    did = document_id(cid, sid)
    now = stamp()
    with catalog.write() as connection:
        if guard is not None:
            guard(connection)
        collection = connection.execute(
            "SELECT state FROM collection WHERE cid=? AND owner=? AND state='active'", (cid, owner)
        ).fetchone()
        if collection is None:
            raise LookupError("collection_unavailable")
        if connection.execute("SELECT 1 FROM revocation WHERE cid=? AND did IN (?, '')", (cid, did)).fetchone():
            raise LookupError("source_revoked")
        prior = connection.execute(
            "SELECT version,raw_hash FROM revision WHERE did=? ORDER BY version DESC LIMIT 1", (did,),
        ).fetchone()
        if prior is None or prior["raw_hash"] != raw_hash:
            version = prior["version"] + 1 if prior else 1
            connection.execute(
                "INSERT INTO blob VALUES(?,?,?,?,?,1) "
                "ON CONFLICT(cid,raw_hash) DO UPDATE SET refs=refs+1",
                (cid, raw_hash, len(payload), f"blobs/{cid}/{raw_hash}", MEDIA_TYPES[extension]),
            )
            connection.execute(
                "INSERT INTO source(sid,cid,kind,external_key,local_label,rights_basis,evidence_ref,acquired_at,consent_version)"
                " VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(sid) DO NOTHING",
                (sid, cid, source_kind, sid, source_key, rights_basis, evidence, now),
            )
            connection.execute(
                "INSERT INTO document(did,cid,sid,status) VALUES(?,?,?,'staged') ON CONFLICT(did) DO NOTHING",
                (did, cid, sid),
            )
            connection.execute(
                "INSERT INTO revision(did,cid,version,title,format,source_label,ingested_at,provenance_ref,raw_hash,"
                "normalized_hash,parse_status,parser_version,metadata)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,'parsed','blocks-1',?)",
                (did, cid, version, source_key, extension, source_key, now, evidence, raw_hash, normal_hash,
                 canonical({"language_hint": language_hint(content), "warnings": warnings})),
            )
            connection.executemany(
                "INSERT INTO block VALUES(?,?,?,?,?,?,?,?)",
                [(did, version, index, block.block.display, block.text, canonical(compact_spans(block.spans)),
                  block.block.kind, canonical(block.block.location)) for index, block in enumerate(normalized)],
            )
            connection.executemany(
                "INSERT INTO chunk VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                ((chunk.chunk_id, did, version, chunk.seq, chunk.start, chunk.end, chunk.normalized_text,
                  chunk.token_count, canonical(chunk.location), chunk.hash, canonical(compact_spans(chunk.span_map)))
                 for chunk in iter_chunks(normalized, did, version)),
            )
            # Write the private copy last so a rejected document leaves no file behind.
            _store_copy(runtime, cid, raw_hash, payload)
        else:
            version = prior["version"]
        row = connection.execute(
            "SELECT d.did FROM document d JOIN revision r ON r.did=d.did "
            "WHERE d.cid=? AND r.normalized_hash=? AND d.status<>'revoked' "
            "AND r.version=(SELECT max(latest.version) FROM revision latest WHERE latest.did=d.did) "
            "AND NOT EXISTS (SELECT 1 FROM revocation x WHERE x.cid=d.cid AND x.did=d.did) "
            "ORDER BY d.did LIMIT 1",
            (cid, normal_hash),
        ).fetchone()
        if on_staged is not None:
            on_staged(connection, did, version)
        return StagedRevision(did, version, row["did"], normal_hash)
