"""Durable job admission, claim, cancellation, and lease recovery."""

from hashlib import sha256
from pathlib import Path
import re
import time
from uuid import uuid4

from findit.store.blobs import BlobStage
from findit.store.catalog import Catalog, canonical, stamp


OUTCOMES = ("added", "updated", "duplicate", "skipped", "failed", "cancelled", "pending")
KEY_PATTERN = re.compile(r"[\x21-\x7e]{16,80}")


class JobError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _counts(outcomes: list[str]) -> dict:
    return {"total": len(outcomes), **{state: outcomes.count(state) for state in OUTCOMES}}


class Jobs:
    def __init__(self, catalog: Catalog, max_pending: int, clock=time.time):
        self.catalog = catalog
        self.max_pending = max_pending
        self.clock = clock

    def admit(self, owner: str, cid: str, key: str, stage: BlobStage,
              rights_basis: str, source_ids: list[str | None], limits: dict) -> tuple[str, bool]:
        if not KEY_PATTERN.fullmatch(key) or not stage.files or len(source_ids) != len(stage.files):
            raise JobError("invalid_import")
        if rights_basis not in {"owner", "permission", "license"}:
            raise JobError("invalid_rights")
        digest = sha256(canonical([
            cid, rights_basis,
            [[file.name, file.media_type, file.sha256, sid] for file, sid in zip(stage.files, source_ids, strict=True)],
        ]).encode()).hexdigest()
        with self.catalog.write() as conn:
            collection = conn.execute(
                "SELECT active_gid, allowed_types FROM collection WHERE cid=? AND owner=? AND state='active'",
                (cid, owner),
            ).fetchone()
            if not collection:
                raise JobError("not_found")
            previous = conn.execute(
                "SELECT job_id,input_digest FROM job WHERE session_owner=? AND idempotency_key=?",
                (owner, key),
            ).fetchone()
            if previous:
                if previous["input_digest"] != digest:
                    raise JobError("idempotency_conflict")
                return previous["job_id"], False
            pending = conn.execute("SELECT count(*) FROM job WHERE state='queued'").fetchone()[0]
            if pending >= self.max_pending:
                raise JobError("queue_full")
            job_id = str(uuid4())
            context = limits | {"rights_basis": rights_basis}
            conn.execute(
                "INSERT INTO job(job_id,cid,kind,session_owner,idempotency_key,input_digest,state,phase,limits,counts,created_at,base_gid) "
                "VALUES (?,?,'import',?,?,?,'queued','validate',?,?,?,?)",
                (job_id, cid, owner, key, digest, canonical(context),
                 canonical(_counts(["pending"] * len(stage.files))), stamp(), collection["active_gid"]),
            )
            for index, (file, sid) in enumerate(zip(stage.files, source_ids, strict=True), 1):
                if sid and not conn.execute("SELECT 1 FROM source WHERE cid=? AND sid=?", (cid, sid)).fetchone():
                    raise JobError("not_found")
                source_handle = canonical({
                    "stage": stage.directory.name, "key": file.key, "extension": file.extension,
                    "name": file.name, "media": file.media_type, "hash": file.sha256, "sid": sid,
                })
                conn.execute(
                    "INSERT INTO job_item(job_id,item_no,source_handle,bytes,status) VALUES (?,?,?,?,'pending')",
                    (job_id, index, source_handle, file.size),
                )
        return job_id, True

    def claim(self) -> str | None:
        with self.catalog.write() as conn:
            if conn.execute("SELECT 1 FROM job WHERE state='running' LIMIT 1").fetchone():
                return None
            row = conn.execute("SELECT job_id FROM job WHERE state='queued' ORDER BY created_at,job_id LIMIT 1").fetchone()
            if row is None:
                return None
            job_id = row["job_id"]
            conn.execute(
                "UPDATE job SET state='running',started_at=?,lease_until=?,"
                "base_gid=(SELECT active_gid FROM collection WHERE cid=job.cid) WHERE job_id=?",
                (stamp(), self.clock()+60, job_id),
            )
            return job_id

    def refresh(self, job_id: str) -> bool:
        with self.catalog.write() as conn:
            changed = conn.execute(
                "UPDATE job SET lease_until=? WHERE job_id=? AND state='running' AND cancel_requested=0 AND lease_until>?",
                (self.clock() + 60, job_id, self.clock()),
            )
            return changed.rowcount == 1

    def cancel(self, owner: str, job_id: str) -> str:
        with self.catalog.write() as conn:
            row = conn.execute("SELECT state FROM job WHERE job_id=? AND session_owner=?", (job_id, owner)).fetchone()
            if row is None:
                raise JobError("not_found")
            state = row["state"]
            if state == "queued":
                self._terminate(conn, job_id, "cancelled", "cancelled")
                return "cancelled"
            if state == "running":
                conn.execute("UPDATE job SET cancel_requested=1 WHERE job_id=?", (job_id,))
                return "cancelling"
            if state == "cancelled":
                return state
            raise JobError("already_finished")

    @staticmethod
    def _terminate(conn, job_id: str, state: str, code: str) -> None:
        conn.execute("UPDATE job_item SET status=?,safe_code=? WHERE job_id=? AND status='pending'",
                     (state, code, job_id))
        outcomes = [row["status"] for row in conn.execute("SELECT status FROM job_item WHERE job_id=?", (job_id,))]
        conn.execute("UPDATE job SET state=?,safe_code=?,counts=?,finished_at=?,lease_until=NULL WHERE job_id=?",
                     (state, code, canonical(_counts(outcomes)), stamp(), job_id))

    def recover_abandoned(self, *, force: bool = False) -> int:
        with self.catalog.write() as conn:
            jobs = conn.execute(
                "SELECT job_id,cancel_requested FROM job WHERE state='running' AND (? OR lease_until<=?)",
                (force, self.clock()),
            ).fetchall()
            for row in jobs:
                state = "cancelled" if row["cancel_requested"] else "failed"
                self._terminate(conn, row["job_id"], state, "worker_interrupted")
            return len(jobs)
