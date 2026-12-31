"""Run one durable intake and publication job at a time."""

from threading import Event, Thread

from findit.index.generations import Generations
from findit.index.recovery import prune_retired, purge_revoked, recover_orphans
from findit.ingest.intake import Intake
from findit.ingest.jobs import Jobs
from findit.ingest.recovery import cleanup_abandoned_stages, cleanup_terminal_stage
from findit.ingest.sandbox import SandboxedParser
from findit.store.catalog import stamp
from findit.store.purge import purge_superseded


class Coordinator:
    def __init__(self, generations: Generations, jobs: Jobs):
        self.generations = generations
        self.jobs = jobs
        self.stop = Event()
        settings = generations.settings
        self.intake = Intake(settings, jobs, SandboxedParser(settings.parser_mib, settings.file_mib))
        self.intake.interrupted = self.stop.is_set
        self.worker: Thread | None = None

    def start(self):
        self.jobs.recover_abandoned(force=True)
        recover_orphans(self.generations)
        for cleanup in (
            lambda: cleanup_abandoned_stages(self.jobs.catalog, self.generations.settings.runtime),
            lambda: prune_retired(self.generations),
        ):
            try:
                cleanup()
            except (OSError, ValueError):
                # Leftover files are not a reason to refuse to start.
                pass
        self.worker = Thread(target=self._run, name="findit-ingest", daemon=True)
        self.worker.start()

    def close(self):
        self.stop.set()
        if self.worker is not None:
            self.worker.join(timeout=32)
            if self.worker.is_alive():
                raise RuntimeError("Ingestion worker did not finish shutdown")

    def _run(self):
        while not self.stop.is_set():
            try:
                self._recover_stuck()
                job_id = self.jobs.claim()
                if job_id is None:
                    purge_revoked(self.generations)
                    self.stop.wait(.3)
                    continue
                self._execute(job_id)
            except Exception:
                self.stop.wait(.5)

    def _recover_stuck(self):
        """Finish jobs left running. This thread runs every job, so none can be active here."""
        catalog = self.jobs.catalog
        with catalog.read() as conn:
            stuck = [row["job_id"] for row in conn.execute("SELECT job_id FROM job WHERE state='running'")]
        if stuck:
            self.jobs.recover_abandoned(force=True)
            for job_id in stuck:
                self._cleanup(job_id)

    def _execute(self, job_id: str):
        catalog = self.jobs.catalog
        try:
            with catalog.read() as conn:
                kind = conn.execute("SELECT kind FROM job WHERE job_id=?", (job_id,)).fetchone()[0]
            if kind == "import":
                self.intake.prepare(job_id)
            with catalog.read() as conn:
                row = conn.execute("SELECT cid,session_owner,state,cancel_requested FROM job WHERE job_id=?", (job_id,)).fetchone()
            with catalog.read() as conn:
                state = conn.execute("SELECT state FROM collection WHERE cid=?", (row["cid"],)).fetchone()[0]
            if kind == "purge" and state == "deleting":
                self._delete_collection(job_id,row["cid"])
            elif row["state"] == "running":
                if row["cancel_requested"] or self.stop.is_set():
                    raise RuntimeError("job_interrupted")
                self.generations.rebuild(row["session_owner"], row["cid"], job_id=job_id)
                if kind == "purge":
                    purge_revoked(self.generations)
        except Exception:
            with catalog.write() as conn:
                row = conn.execute("SELECT state,cancel_requested FROM job WHERE job_id=?", (job_id,)).fetchone()
                if row and row["state"] == "running":
                    state = "cancelled" if row["cancel_requested"] or self.stop.is_set() else "failed"
                    self.jobs._terminate(conn, job_id, state, "worker_interrupted" if state == "cancelled" else "ingest_failed")
        self._cleanup(job_id)
        try:
            prune_retired(self.generations)
            purge_superseded(catalog, self.generations.settings.runtime)
        except (ValueError, OSError):
            # An index version still in use is removed after a later job.
            pass

    def _cleanup(self, job_id: str):
        try:
            cleanup_terminal_stage(self.jobs.catalog, self.generations.settings.runtime, job_id)
        except (ValueError, OSError):
            # Journal and original bytes remain available for a safe retry.
            pass

    def _delete_collection(self, job_id, cid):
        catalog = self.jobs.catalog
        for _ in range(25):
            purge_revoked(self.generations)
            with catalog.write() as conn:
                pending = conn.execute("SELECT 1 FROM revocation WHERE cid=? AND purge_status='pending'", (cid,)).fetchone()
                if not pending:
                    conn.execute("UPDATE collection SET state='deleted',updated_at=? WHERE cid=?", (stamp(),cid))
                    conn.execute("UPDATE job SET state='succeeded',phase='commit',lease_until=NULL,finished_at=? WHERE job_id=?",
                                 (stamp(),job_id))
                    return
            if self.stop.wait(.2):
                break
        raise RuntimeError("purge_pending")
