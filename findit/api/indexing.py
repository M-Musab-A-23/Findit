"""Index and deletion jobs, all under local collection scope."""

from hashlib import sha256
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from findit.api.errors import problem
from findit.ingest.jobs import KEY_PATTERN
from findit.store.catalog import canonical, stamp


router = APIRouter(prefix="/api/v1")


class Rebuild(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: str
    base_gid: str | None
    require_vectors: bool = False


def _enqueue(conn, cid, owner, key, digest, gid, kind):
    job_id = str(uuid4())
    conn.execute(
        "INSERT INTO job(job_id,cid,kind,session_owner,idempotency_key,input_digest,state,phase,limits,counts,created_at,base_gid) "
        "VALUES(?,?,?,?,?,?,'queued','lexical','{}',?,?,?)",
        (job_id,cid,kind,owner,key,digest,canonical({"total":0,"added":0,"updated":0,"duplicate":0,
                                                    "skipped":0,"failed":0,"cancelled":0,"pending":0}),stamp(),gid),
    )
    return job_id


def _accepted(job_id):
    return JSONResponse({"job_id": job_id, "state": "queued"}, status_code=202,
                        headers={"Location": f"/api/v1/jobs/{job_id}"})


@router.get("/collections/{cid}/index")
def index_status(request: Request, cid: str):
    catalog = request.app.state.catalog
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "Catalog unavailable.", True)
    with catalog.read() as conn:
        row = conn.execute(
            "SELECT c.active_gid,g.docs,g.chunks,c.state FROM collection c LEFT JOIN generation g "
            "ON (c.cid,c.active_gid)=(g.cid,g.gid) WHERE c.cid=? AND c.owner=? AND c.state<>'deleted'",
            (cid,request.app.state.owner),
        ).fetchone()
        if not row:
            return problem(request, 404, "not_found", "Collection unavailable.")
        job = conn.execute(
            "SELECT job_id FROM job WHERE cid=? AND state IN ('queued','running') ORDER BY created_at LIMIT 1", (cid,),
        ).fetchone()
        return {"gid":row["active_gid"],"state":"building" if job else "ready" if row["active_gid"] else "empty",
                "docs":row["docs"] or 0,"chunks":row["chunks"] or 0,"vector":"off","active_job_id":job[0] if job else None}


@router.post("/collections/{cid}/index", status_code=202)
def rebuild(request: Request, cid: str, body: Rebuild):
    jobs = request.app.state.jobs
    if jobs is None:
        return problem(request, 503, "index_unavailable", "Index jobs unavailable.", True)
    if body.require_vectors:
        return problem(request, 503, "vector_unavailable", "Compatible vectors are unavailable.")
    key, owner = request.headers.get("idempotency-key",""), request.app.state.owner
    if not KEY_PATTERN.fullmatch(key) or body.operation != "rebuild":
        return problem(request, 422, "invalid_rebuild", "Provide a rebuild operation and idempotency key.")
    digest = sha256(canonical([cid,body.operation,body.base_gid]).encode()).hexdigest()
    with jobs.catalog.write() as conn:
        row = conn.execute(
            "SELECT active_gid FROM collection WHERE cid=? AND owner=? AND state='active'", (cid,owner),
        ).fetchone()
        if not row:
            return problem(request, 404, "not_found", "Collection unavailable.")
        previous = conn.execute("SELECT job_id,input_digest FROM job WHERE session_owner=? AND idempotency_key=?",
                                (owner,key)).fetchone()
        if previous:
            if previous["input_digest"] != digest:
                return problem(request, 409, "idempotency_conflict", "This key has different fields.")
            return _accepted(previous["job_id"])
        if row["active_gid"] != body.base_gid:
            return problem(request, 409, "stale_generation", "Refresh the collection before rebuilding.")
        if conn.execute("SELECT count(*) FROM job WHERE state='queued'").fetchone()[0] >= jobs.max_pending:
            response = problem(request, 429, "queue_full", "The job queue is full.", True)
            response.headers["Retry-After"] = "5"
            return response
        return _accepted(_enqueue(conn,cid,owner,key,digest,row["active_gid"],"rebuild"))


@router.delete("/documents/{did}", status_code=202)
def delete_document(request: Request, did: str):
    jobs = request.app.state.jobs
    searcher = request.app.state.searcher
    if jobs is None or searcher is None:
        return problem(request, 503, "index_unavailable", "Deletion is unavailable.", True)
    key, owner = request.headers.get("idempotency-key",""), request.app.state.owner
    if_match = request.headers.get("if-match")
    if if_match is None:
        return problem(request, 428, "precondition_required", "Confirm the current revision.")
    if not KEY_PATTERN.fullmatch(key):
        return problem(request, 422, "idempotency_required", "Provide an idempotency key.")
    digest = sha256(canonical(["delete_document",did,if_match]).encode()).hexdigest()
    with searcher.generations.leases.lock, jobs.catalog.write() as conn:
        previous = conn.execute("SELECT job_id,input_digest FROM job WHERE session_owner=? AND idempotency_key=?",
                                (owner,key)).fetchone()
        if previous:
            if previous["input_digest"] != digest:
                return problem(request, 409, "idempotency_conflict", "This key has different fields.")
            return _accepted(previous["job_id"])
        row = conn.execute(
            "SELECT d.cid,d.current_version,c.epoch,c.active_gid FROM document d JOIN collection c ON d.cid=c.cid "
            "WHERE d.did=? AND d.status='active' AND c.owner=? AND c.state='active'", (did,owner),
        ).fetchone()
        if not row:
            return problem(request, 404, "not_found", "Document unavailable.")
        if if_match != f'"{row["current_version"]}"':
            return problem(request, 412, "stale_revision", "Review the current revision.")
        if conn.execute("SELECT count(*) FROM job WHERE state='queued'").fetchone()[0] >= jobs.max_pending:
            response = problem(request, 429, "queue_full", "The job queue is full.", True)
            response.headers["Retry-After"] = "5"
            return response
        epoch = row["epoch"] + 1
        cid = row["cid"]
        conn.execute("UPDATE collection SET epoch=?,updated_at=? WHERE cid=?", (epoch,stamp(),cid))
        conn.execute("UPDATE document SET status='revoked' WHERE did=?", (did,))
        conn.execute(
            "INSERT INTO revocation VALUES(?,?,?,?,?,'pending',?)",
            (cid,epoch,did,row["current_version"],"local_delete",stamp()),
        )
        job = _enqueue(conn,cid,owner,key,digest,row["active_gid"],"purge")
    searcher.traces.invalidate(request.state.session.id)
    return _accepted(job)


@router.delete("/collections/{cid}", status_code=202)
def delete_collection(request: Request, cid: str):
    jobs = request.app.state.jobs
    searcher = request.app.state.searcher
    if jobs is None or searcher is None:
        return problem(request, 503, "index_unavailable", "Deletion is unavailable.", True)
    key, owner = request.headers.get("idempotency-key",""), request.app.state.owner
    if_match = request.headers.get("if-match")
    if if_match is None:
        return problem(request, 428, "precondition_required", "Confirm the collection version.")
    if not KEY_PATTERN.fullmatch(key):
        return problem(request, 422, "idempotency_required", "Provide an idempotency key.")
    digest = sha256(canonical(["delete_collection",cid,if_match]).encode()).hexdigest()
    with searcher.generations.leases.lock, jobs.catalog.write() as conn:
        previous = conn.execute("SELECT job_id,input_digest FROM job WHERE session_owner=? AND idempotency_key=?",
                                (owner,key)).fetchone()
        if previous:
            if previous["input_digest"] != digest:
                return problem(request, 409, "idempotency_conflict", "This key has different fields.")
            return _accepted(previous["job_id"])
        row = conn.execute(
            "SELECT epoch,active_gid FROM collection WHERE cid=? AND owner=? AND state='active'", (cid,owner)
        ).fetchone()
        if row is None:
            return problem(request, 404, "not_found", "Collection unavailable.")
        if if_match != f'"{row["epoch"]}"':
            return problem(request, 412, "stale_collection", "Review the current collection version.")
        if conn.execute("SELECT count(*) FROM job WHERE state='queued'").fetchone()[0] >= jobs.max_pending:
            response = problem(request, 429, "queue_full", "The job queue is full.", True)
            response.headers["Retry-After"] = "5"
            return response
        epoch = row["epoch"]+1
        now = stamp()
        conn.execute("UPDATE collection SET state='deleting',epoch=?,active_gid=NULL,updated_at=? WHERE cid=?",
                     (epoch,now,cid))
        conn.execute("UPDATE generation SET state='retired' WHERE cid=? AND state='active'", (cid,))
        conn.execute(
            "INSERT INTO revocation SELECT cid,?,did,NULL,'collection_delete','pending',? FROM document WHERE cid=?",
            (epoch,now,cid),
        )
        conn.execute("UPDATE document SET status='revoked' WHERE cid=?", (cid,))
        prior = conn.execute("SELECT job_id FROM job WHERE cid=? AND state='queued'", (cid,)).fetchall()
        for item in prior:
            jobs._terminate(conn,item["job_id"],"cancelled","collection_deleted")
        conn.execute("UPDATE job SET cancel_requested=1 WHERE cid=? AND state='running'", (cid,))
        job = _enqueue(conn,cid,owner,key,digest,None,"purge")
    searcher.traces.invalidate(request.state.session.id)
    return _accepted(job)
