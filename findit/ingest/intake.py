"""Validate staged batches and prepare unpublished revisions."""

from hashlib import sha256
import json
import re
from shutil import disk_usage

from findit.config import Settings, checked_path
from findit.ingest.jobs import JobError, Jobs, OUTCOMES
from findit.ingest.parsers import ParseError
from findit.ingest.stage import StagedRevision, stage_parsed


OPAQUE = re.compile("[0-9a-f]{32}")
DISK_RESERVE = 2 * 1024 * 1024 * 1024


class Intake:
    def __init__(self, settings: Settings, jobs: Jobs, parser):
        self.settings = settings
        self.jobs = jobs
        self.parser = parser
        self.interrupted = lambda: False

    def _read_stage(self, handle: dict, size: int) -> bytes:
        if not (OPAQUE.fullmatch(handle["stage"]) and OPAQUE.fullmatch(handle["key"])):
            raise ParseError("invalid_staging_key")
        parent = checked_path(self.settings.runtime / "staging" / handle["stage"])
        path = parent / handle["key"]
        if path.is_symlink() or not path.is_file():
            raise ParseError("invalid_staging_key")
        if disk_usage(self.settings.runtime).free < DISK_RESERVE + size:
            raise ParseError("disk_reserve")
        cap = self.settings.file_mib * 1024 * 1024
        with path.open("rb") as stream:
            payload = stream.read(cap + 1)
        if len(payload) != size or size > cap or sha256(payload).hexdigest() != handle["hash"]:
            raise ParseError("staged_bytes_changed")
        return payload

    def _same_name(self, cid: str, name: str, claimed: set[str]) -> str | None:
        """Treat a file with a known name as its new version, once per batch."""
        with self.jobs.catalog.read() as conn:
            rows = conn.execute(
                "SELECT s.sid,s.local_label,d.did FROM source s JOIN document d ON d.sid=s.sid "
                "WHERE s.cid=? AND s.kind='upload' AND d.status<>'revoked' AND NOT EXISTS "
                "(SELECT 1 FROM revocation x WHERE x.cid=d.cid AND x.did=d.did) "
                "ORDER BY d.current_version IS NULL,s.acquired_at DESC,s.sid", (cid,),
            ).fetchall()
        folded = name.casefold()
        return next((row["sid"] for row in rows
                     if row["local_label"].casefold() == folded and row["did"] not in claimed), None)

    def prepare(self, job_id: str) -> list[StagedRevision]:
        """Parse and stage pending items. Publication owns the terminal commit."""
        catalog = self.jobs.catalog
        with catalog.read() as conn:
            job = conn.execute(
                "SELECT j.*,c.allowed_types,c.owner FROM job j JOIN collection c ON j.cid=c.cid "
                "WHERE j.job_id=? AND j.state='running' AND c.state='active'", (job_id,),
            ).fetchone()
            if job is None:
                raise JobError("not_running")
            items = conn.execute(
                "SELECT * FROM job_item WHERE job_id=? AND status='pending' AND did IS NULL ORDER BY item_no",
                (job_id,),
            ).fetchall()
        permitted = set(json.loads(job["allowed_types"]))
        stage = []
        claimed: set[str] = set()

        def guard(conn):
            active = conn.execute(
                "SELECT 1 FROM job j JOIN collection c ON j.cid=c.cid WHERE j.job_id=? "
                "AND j.state='running' AND j.cancel_requested=0 AND j.lease_until>? "
                "AND c.state='active' AND c.active_gid IS j.base_gid",
                (job_id, self.jobs.clock()),
            ).fetchone()
            if not active:
                raise JobError("job_interrupted")

        def stopped():
            if self.interrupted():
                return True
            with catalog.read() as conn:
                try:
                    guard(conn)
                except JobError:
                    return True
            return False

        for item in items:
            if not self.jobs.refresh(job_id):
                raise JobError("job_interrupted")
            handle = json.loads(item["source_handle"])
            try:
                if handle["extension"] not in permitted:
                    raise ParseError("format_not_allowed")
                payload = self._read_stage(handle, item["bytes"])
                blocks, warnings = self.parser.parse(
                    handle["extension"], handle["media"], payload, cancelled=stopped,
                )

                # Parsing can use half of the lease, so renew it before a long write.
                if not self.jobs.refresh(job_id):
                    raise JobError("job_interrupted")

                def record(conn, did, version):
                    conn.execute("UPDATE job_item SET did=?,attempted_version=? WHERE job_id=? AND item_no=?",
                                 (did, version, job_id, item["item_no"]))

                sid = handle["sid"] or self._same_name(job["cid"], handle["name"], claimed)
                revision = stage_parsed(
                    catalog, self.settings.runtime, job["owner"], job["cid"], handle["name"],
                    handle["extension"], payload, blocks, warnings, source_kind="upload",
                    rights_basis=json.loads(job["limits"])["rights_basis"], evidence=job_id,
                    sid=sid, guard=guard, on_staged=record,
                )
                stage.append(revision)
                claimed.add(revision.did)
            except (ValueError, LookupError, RuntimeError) as err:
                # A problem with one file must not discard the rest of the batch.
                code = str(err) if isinstance(err, ParseError) else "file_unreadable"
                if code == "cancelled":
                    raise JobError("job_interrupted") from err
                with catalog.write() as conn:
                    guard(conn)
                    conn.execute(
                        "UPDATE job_item SET status='failed',safe_code=? WHERE job_id=? AND item_no=?",
                        (code, job_id, item["item_no"]),
                    )
        with catalog.write() as conn:
            guard(conn)
            outcomes = conn.execute(
                "SELECT status, count(*) AS count FROM job_item WHERE job_id=? GROUP BY status", (job_id,),
            ).fetchall()
            counts = dict(outcomes)
            counts = {"total": sum(counts.values()),
                      **{key: counts.get(key, 0) for key in OUTCOMES}}
            if counts["failed"] == counts["total"]:
                self.jobs._terminate(conn, job_id, "failed", "no_usable_inputs")
            else:
                conn.execute("UPDATE job SET phase='lexical', counts=? WHERE job_id=?",
                             (json.dumps(counts, separators=(",", ":")), job_id))
        return stage
