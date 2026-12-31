"""Build immutable generations and compare-and-swap their catalog pointers."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from findit.config import Settings, checked_path
from findit.index.manifest import file_digest
from findit.index.reader import Reader
from findit.index.writer import IndexInput, build_index
from findit.search.vector import write_vectors
from findit.ingest.jobs import OUTCOMES
from findit.store.catalog import Catalog, canonical, derived_id, stamp
from findit.store.leases import GenerationLeases


def _opaque(value: str) -> str:
    if str(UUID(value)) != value:
        raise ValueError("Invalid generation or collection identifier")
    return value


class Generations:
    def __init__(self, catalog: Catalog, settings: Settings):
        self.catalog = catalog
        self.settings = settings
        self.leases = GenerationLeases()
        self._readers: dict[tuple[str, str], Reader] = {}

    def snapshot(self, owner: str, collection_ids: tuple[str, ...]) -> tuple:
        with self.catalog.read() as conn:
            return self._snapshot(conn, owner, collection_ids)

    @staticmethod
    def _snapshot(conn, owner, collection_ids):
        result = []
        for cid in sorted(set(collection_ids)):
            row = conn.execute(
                "SELECT active_gid,epoch,state FROM collection WHERE cid=? AND owner=?", (cid, owner),
            ).fetchone()
            if row is None or row["state"] == "deleted":
                raise LookupError("collection_unavailable")
            if row["state"] != "active":
                raise RuntimeError("collection_unavailable")
            result.append((cid, row["active_gid"], row["epoch"]))
        return tuple(result)

    def pin(self, owner: str, collection_ids: tuple[str, ...]):
        return self.leases.pin(lambda: self.snapshot(owner, collection_ids))

    def reader(self, cid: str, gid: str) -> Reader:
        with self.leases.lock:
            entry = (cid, gid)
            if entry not in self._readers:
                result = Reader(self._directory(cid) / _opaque(gid))
                if (result.manifest["cid"], result.manifest["gid"]) != entry:
                    raise ValueError("Generation identity mismatch")
                self._readers[entry] = result
            return self._readers[entry]

    def _directory(self, cid: str) -> Path:
        return checked_path(self.settings.runtime / "generations" / _opaque(cid))

    def _revisions(self, conn, cid, job_id, fixtures):
        current = {
            row["did"]: row["current_version"] for row in conn.execute(
                "SELECT d.did,d.current_version FROM document d WHERE d.cid=? AND d.current_version IS NOT NULL "
                "AND d.status='active' AND NOT EXISTS (SELECT 1 FROM revocation x WHERE x.cid=d.cid AND x.did=d.did)", (cid,)
            )
        }
        if job_id is not None:
            for row in conn.execute(
                "SELECT did,attempted_version FROM job_item WHERE job_id=? AND status='pending' AND did IS NOT NULL",
                (job_id,),
            ):
                current[row["did"]] = row["attempted_version"]
        if fixtures:
            for row in conn.execute(
                "SELECT r.did,max(r.version) AS version FROM revision r JOIN document d ON r.did=d.did "
                "JOIN source s ON s.sid=d.sid WHERE d.cid=? AND s.kind='fixture' AND d.status<>'revoked' "
                "AND NOT EXISTS (SELECT 1 FROM revocation x WHERE x.cid=d.cid AND x.did=d.did) GROUP BY r.did",
                (cid,),
            ):
                current[row["did"]] = row["version"]
        return tuple(sorted(current.items()))

    def _members(self, conn, revisions):
        members = {}
        arrivals = {}
        for did, version in revisions:
            revision = conn.execute(
                "SELECT * FROM revision WHERE did=? AND version=? AND parse_status='parsed'", (did, version)
            ).fetchone()
            if revision is None:
                raise ValueError("Missing parsed revision")
            members[did] = dict(revision)
            # The copy that was searchable first keeps its place. Later copies are duplicates.
            arrivals[did] = tuple(conn.execute(
                "SELECT d.current_version IS NULL,s.acquired_at,d.did FROM document d JOIN source s ON s.sid=d.sid "
                "WHERE d.did=?", (did,),
            ).fetchone())
        representatives = {}
        for did in sorted(members, key=arrivals.__getitem__):
            members[did]["representative"] = representatives.setdefault(members[did]["normalized_hash"], did)
        return members

    def _inputs(self, conn, members):
        for did, row in members.items():
            if row["representative"] != did:
                continue
            version = row["version"]
            title = row["title"]
            if row["provenance_ref"] != "E1" and title:
                yield IndexInput(did, version, -1, derived_id([did, version, "title"]), title,
                                 title, row["source_label"], row["format"], row["published_at"], row["language"],
                                 0, len(title), {"kind": "title"})
            for chunk in conn.execute("SELECT * FROM chunk WHERE did=? AND version=? ORDER BY seq", (did, version)):
                location = json.loads(chunk["location"])
                yield IndexInput(
                    did, version, chunk["seq"], chunk["chunk_id"], chunk["normalized_text"], title,
                    row["source_label"], row["format"], row["published_at"], row["language"], chunk["start"],
                    chunk["end"], location, location.get("kind") == "code" or row["format"] == "md",
                )

    def rebuild(self, owner: str, cid: str, *, job_id: str | None = None, fixtures: bool = False,
                after_rename=lambda: None, embedder=None) -> str:
        gid = str(uuid4())
        parent = self._directory(cid)
        parent.mkdir(parents=True, exist_ok=True)
        staged = parent / (".staging-" + gid)
        with self.catalog.read() as conn:
            _, previous, epoch = self._snapshot(conn, owner, (cid,))[0]
            revisions = self._revisions(conn, cid, job_id, fixtures)
            members = self._members(conn, revisions)
            config = sha256(canonical({"k1": self.settings.k1, "b": self.settings.b}).encode()).hexdigest()
            manifest = build_index(staged, cid=cid, gid=gid, parent=previous,
                                   inputs=self._inputs(conn, members), config_hash=config)
            if embedder is not None:
                model = embedder.describe()
                if model.fixture and not fixtures:
                    raise ValueError("Fixture vectors cannot be attached to imported documents")

                def entries():
                    batch = []
                    for entry in self._inputs(conn,members):
                        batch.append(entry)
                        if len(batch)==4:
                            yield from encode_batch(batch)
                            batch.clear()
                    if batch:
                        yield from encode_batch(batch)

                def encode_batch(batch):
                    vectors = embedder.encode("document",[entry.text for entry in batch])
                    for entry,vector in zip(batch,vectors,strict=True):
                        yield entry.chunk_id,sha256(entry.text.encode()).hexdigest(),vector

                write_vectors(staged,cid,gid,model,entries(),fixture=model.fixture)
                manifest["embedding"] = {
                    "model":model.name,"dimension":model.dimension,"model_hash":model.model_hash,
                    "tokenizer_hash":model.tokenizer_hash,"provider_version":model.provider_version,
                    "manifest_hash":file_digest(staged/"vector_manifest.json"),"fixture":model.fixture,
                }
                manifest["build_key"] = sha256(canonical([manifest["build_key"],manifest["embedding"]]).encode()).hexdigest()
                with (staged/"manifest.json").open("wb") as stream:
                    stream.write((canonical(manifest)+"\n").encode())
                    stream.flush()
                    os.fsync(stream.fileno())
        final = parent / gid
        os.rename(staged, final)
        after_rename()
        with self.leases.lock, self.catalog.write() as conn:
            if self._snapshot(conn, owner, (cid,)) != ((cid, previous, epoch),):
                raise RuntimeError("stale_generation")
            if self._revisions(conn, cid, job_id, fixtures) != revisions:
                raise RuntimeError("stale_revision")
            if job_id is not None:
                active = conn.execute(
                    "SELECT 1 FROM job WHERE job_id=? AND cid=? AND state='running' AND phase='lexical' "
                    "AND cancel_requested=0 AND base_gid IS ?", (job_id, cid, previous),
                ).fetchone()
                if not active:
                    raise RuntimeError("job_interrupted")
            if previous:
                conn.execute("UPDATE generation SET state='retired' WHERE cid=? AND gid=?", (cid, previous))
            stat = manifest["stats"]
            conn.execute(
                "INSERT INTO generation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid,gid,previous,manifest["build_key"],config,manifest["corpus_hash"],file_digest(final / "manifest.json"),
                 "active",stamp(),stat["docs"],stat["chunks"],stat["tokens"],manifest["files"][0]["bytes"]),
            )
            conn.executemany(
                "INSERT INTO member(cid,gid,did,version,representative_did,document_length) VALUES (?,?,?,?,?,?)",
                [(cid,gid,did,version,members[did]["representative"],
                  conn.execute("SELECT coalesce(sum(token_count),0) FROM chunk WHERE did=? AND version=?",
                               (did,version)).fetchone()[0]) for did,version in revisions],
            )
            if job_id is not None:
                items = conn.execute(
                    "SELECT item_no,did,attempted_version FROM job_item WHERE job_id=? AND status='pending'",
                    (job_id,),
                ).fetchall()
                for item in items:
                    did = item["did"]
                    if did not in members:
                        raise RuntimeError("Unprepared job item cannot be published")
                    row = conn.execute("SELECT current_version FROM document WHERE did=?", (did,)).fetchone()
                    if members[did]["representative"] != did or row[0] == item["attempted_version"]:
                        outcome = "duplicate"
                    else:
                        outcome = "updated" if row[0] is not None else "added"
                    conn.execute("UPDATE job_item SET status=? WHERE job_id=? AND item_no=?", (outcome, job_id, item["item_no"]))
                counts = Counter(row["status"] for row in conn.execute("SELECT status FROM job_item WHERE job_id=?", (job_id,)))
                payload = {"total": sum(counts.values()), **{k: counts[k] for k in OUTCOMES}}
                conn.execute(
                    "UPDATE job SET state=?,phase='commit',counts=?,output_gid=?,finished_at=?,lease_until=NULL WHERE job_id=?",
                    ("partial" if counts["failed"] or counts["skipped"] else "succeeded", canonical(payload), gid, stamp(), job_id),
                )
            conn.executemany("UPDATE document SET current_version=?,status='active' WHERE did=?",
                             [(version,did) for did,version in revisions])
            conn.execute("UPDATE collection SET active_gid=?,updated_at=? WHERE cid=?", (gid, stamp(), cid))
        return gid
