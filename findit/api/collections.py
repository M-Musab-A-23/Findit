"""Collection, document and job projections."""

import json
from hashlib import sha256
import sqlite3
from time import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from findit.ingest.jobs import JobError, KEY_PATTERN
from findit.ingest.recovery import cleanup_terminal_stage
from findit.store.catalog import canonical, stamp

from findit.api.errors import problem
from findit.api.paging import decode, page


router = APIRouter(prefix="/api/v1")


def _catalog(request: Request):
    return request.app.state.catalog


def _item(row) -> dict:
    return {
        "cid": row["cid"], "name": row["name"], "visibility": row["visibility"],
        "allowed_types": json.loads(row["allowed_types"]), "state": row["state"],
        "gid": row["active_gid"], "epoch": row["epoch"], "docs": row["docs"] or 0,
        "chunks": row["chunks"] or 0, "updated_at": row["updated_at"],
    }


class NewCollection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=80)
    visibility: Literal["private"]
    allowed_types: list[Literal["txt", "md", "html", "csv", "pdf", "docx"]] = Field(min_length=1, max_length=6)


@router.post("/collections", status_code=201)
def create_collection(request: Request, data: NewCollection):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    owner = request.app.state.owner
    key = request.headers.get("idempotency-key", "")
    name = data.name.strip()
    if not name or not KEY_PATTERN.fullmatch(key):
        return problem(request, 422, "invalid_collection", "Provide a name and idempotency key.")
    types = sorted(set(data.allowed_types))
    fingerprint = sha256(canonical(["create_collection", name, types]).encode()).hexdigest()
    now = time()
    try:
        with catalog.write() as conn:
            conn.execute("DELETE FROM mutation_receipt WHERE expires_at <= ?", (now,))
            existing = conn.execute(
                "SELECT fingerprint,result_id FROM mutation_receipt WHERE owner=? AND operation_key=?",
                (owner, key),
            ).fetchone()
            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    return problem(request, 409, "idempotency_conflict", "This key was used with different fields.")
                cid = existing["result_id"]
            else:
                cid = str(uuid4())
                timestamp = stamp()
                conn.execute(
                    "INSERT INTO collection(cid,owner,name,allowed_types,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                    (cid, owner, name, canonical(types), timestamp, timestamp),
                )
                conn.execute("INSERT INTO mutation_receipt VALUES (?,?,?,?,?)", (owner, key, fingerprint, cid, now + 86400))
            row = conn.execute(
                "SELECT c.*,g.docs,g.chunks FROM collection c LEFT JOIN generation g ON c.cid=g.cid AND c.active_gid=g.gid "
                "WHERE c.cid=? AND c.owner=?", (cid, owner),
            ).fetchone()
    except sqlite3.IntegrityError:
        return problem(request, 409, "collection_exists", "A collection already uses that name.")
    return JSONResponse(_item(row), status_code=201, headers={"Location": f"/api/v1/collections/{cid}"})


@router.post("/jobs/{job_id}/cancel")
def cancel_job(request: Request, job_id: str):
    jobs = request.app.state.jobs
    if jobs is None:
        return problem(request, 503, "jobs_unavailable", "The jobs service is unavailable.", True)
    try:
        state = jobs.cancel(request.app.state.owner, job_id)
    except JobError as error:
        return problem(request, 404 if error.code == "not_found" else 409, error.code,
                       "The job could not be cancelled.")
    if state == "cancelled":
        try:
            cleanup_terminal_stage(jobs.catalog, request.app.state.settings.runtime, job_id)
        except (OSError, ValueError):
            return JSONResponse({"state": state, "cancel_requested": False, "purge_pending": True})
    return JSONResponse({"state": state, "cancel_requested": state == "cancelling"},
                        status_code=202 if state == "cancelling" else 200)


def _job(row) -> dict:
    return {
        "job_id": row["job_id"], "cid": row["cid"], "kind": row["kind"], "state": row["state"],
        "phase": row["phase"], "cancel_requested": bool(row["cancel_requested"]),
        "counts": json.loads(row["counts"]), "output_gid": row["output_gid"],
        "warnings": [row["safe_code"]] if row["safe_code"] else [],
    }


@router.get("/collections")
def collections(request: Request, limit: int = Query(20, ge=1, le=50), cursor: str | None = Query(None, max_length=1000)):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    try:
        after = decode("collections", cursor, 2)
    except ValueError:
        return problem(request, 422, "invalid_cursor", "Reload the list.")
    with catalog.read() as conn:
        rows = conn.execute(
            """SELECT c.*,g.docs,g.chunks FROM collection c
               LEFT JOIN generation g ON c.cid=g.cid AND c.active_gid=g.gid
               WHERE c.owner=? AND c.state='active' AND (? OR (c.name,c.cid)>(?,?)) ORDER BY c.name,c.cid LIMIT ?""",
            (request.app.state.owner, after is None, *(after or ("", "")), limit + 1),
        ).fetchall()
    rows, following = page("collections", rows, limit, lambda row: [row["name"], row["cid"]])
    return {"items": [_item(row) for row in rows], "next_cursor": following}


@router.get("/collections/{cid}")
def detail(request: Request, cid: str):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    with catalog.read() as conn:
        row = conn.execute(
            """SELECT c.*,g.docs,g.chunks,g.bytes FROM collection c
               LEFT JOIN generation g ON c.cid=g.cid AND c.active_gid=g.gid
               WHERE c.owner=? AND c.cid=? AND c.state='active'""",
            (request.app.state.owner, cid),
        ).fetchone()
        if row is None:
            return problem(request, 404, "not_found", "The collection is unavailable.")
        latest = conn.execute(
            "SELECT job_id FROM job WHERE cid=? ORDER BY created_at DESC,job_id DESC LIMIT 1", (cid,),
        ).fetchone()
        purge = conn.execute("SELECT 1 FROM revocation WHERE cid=? AND purge_status='pending'", (cid,)).fetchone()
        formats = conn.execute(
            """SELECT r.format, count(*) FROM member m JOIN revision r ON (m.did,m.version)=(r.did,r.version)
                WHERE m.cid=? AND m.gid=? AND NOT m.deleted GROUP BY r.format""", (cid, row["active_gid"]),
        ).fetchall()
    return _item(row) | {"bytes": row["bytes"] or 0, "format_counts": dict(formats),
                         "last_job_id": latest["job_id"] if latest else None,
                         "purge_pending": purge is not None, "recent_changes": []}


@router.get("/collections/{cid}/documents")
def documents(request: Request, cid: str, limit: int = Query(20, ge=1, le=50),
              cursor: str | None = Query(None, max_length=1000)):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    try:
        after = decode("documents:" + cid, cursor, 2)
    except ValueError:
        return problem(request, 422, "invalid_cursor", "Reload the list.")
    with catalog.read() as conn:
        found = conn.execute("SELECT active_gid FROM collection WHERE cid=? AND owner=? AND state='active'",
                             (cid, request.app.state.owner)).fetchone()
        if found is None:
            return problem(request, 404, "not_found", "The collection is unavailable.")
        rows = conn.execute(
            """SELECT d.did,r.version,r.title,r.format,r.ingested_at,b.size,m.representative_did,
                      (SELECT o.title FROM document x JOIN revision o ON (o.did,o.version)=(x.did,x.current_version)
                       WHERE x.did=m.representative_did) AS original
               FROM document d JOIN revision r ON (r.did,r.version)=(d.did,d.current_version)
               JOIN blob b ON (b.cid,b.raw_hash)=(r.cid,r.raw_hash)
               LEFT JOIN member m ON (m.cid,m.gid,m.did)=(d.cid,?,d.did)
               WHERE d.cid=? AND d.status='active' AND (? OR (r.title COLLATE NOCASE,d.did)>(?,?))
               ORDER BY r.title COLLATE NOCASE,d.did LIMIT ?""",
            (found["active_gid"], cid, after is None, *(after or ("", "")), limit + 1),
        ).fetchall()
    rows, following = page("documents:" + cid, rows, limit, lambda row: [row["title"], row["did"]])
    return {"items": [{
        "did": row["did"], "version": row["version"], "title": row["title"], "format": row["format"],
        "bytes": row["size"], "added_at": row["ingested_at"],
        "duplicate_of": row["original"] if row["representative_did"] not in (None, row["did"]) else None,
    } for row in rows], "next_cursor": following}


@router.get("/jobs")
def jobs_list(request: Request, cid: str | None = None, state: str | None = None,
              limit: int = Query(20, ge=1, le=50), cursor: str | None = Query(None, max_length=1000)):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request,503,"catalog_unavailable","The catalog is unavailable.",True)
    try:
        before = decode("jobs", cursor, 2)
    except ValueError:
        return problem(request,422,"invalid_cursor","Reload the list.")
    with catalog.read() as conn:
        jobs = conn.execute(
            "SELECT * FROM job WHERE session_owner=? AND (? IS NULL OR cid=?) AND (? IS NULL OR state=?) "
            "AND (? OR (created_at,job_id)<(?,?)) ORDER BY created_at DESC,job_id DESC LIMIT ?",
            (request.app.state.owner,cid,cid,state,state,before is None,*(before or ("","")),limit+1),
        ).fetchall()
    jobs, following = page("jobs", jobs, limit, lambda row: [row["created_at"], row["job_id"]])
    return {"items":[_job(row) for row in jobs],"next_cursor":following}


@router.get("/jobs/{job_id}")
def job_status(request: Request, job_id: str):
    catalog = _catalog(request)
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    with catalog.read() as conn:
        row = conn.execute("SELECT * FROM job WHERE job_id=? AND session_owner=?",
                           (job_id, request.app.state.owner)).fetchone()
        if row is None:
            return problem(request, 404, "not_found", "The job is unavailable.")
        items = conn.execute(
            """SELECT i.item_no,i.status AS outcome,i.safe_code,i.did,CASE
                 WHEN c.state='active' AND coalesce(d.status,'')<>'revoked' THEN json_extract(i.source_handle,'$.name')
               END AS name
               FROM job_item i JOIN job j ON j.job_id=i.job_id JOIN collection c ON c.cid=j.cid
               LEFT JOIN document d ON d.did=i.did WHERE i.job_id=? ORDER BY i.item_no""",
            (job_id,),
        ).fetchall()
    return _job(row) | {"items": [dict(item) for item in items]}
