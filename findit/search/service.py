"""Authorize snapshots, retrieve document pages, and hydrate only returned excerpts."""

from dataclasses import replace
from datetime import date, timezone
import json
from threading import BoundedSemaphore
from time import monotonic

from findit.index.generations import Generations
from findit.search.cache import TraceRegistry
from findit.search.lexical import Filters, rank
from findit.search.parse import parse_query
from findit.search.semantic import ExactSemantic, hybrid
from findit.ingest.normalize import expand_spans
from findit.search.tokens import display_span, tokenize


class SearchError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


class SearchService:
    def __init__(self, generations: Generations, semantic: ExactSemantic | None = None):
        self.generations = generations
        self.semantic = semantic
        self.traces = TraceRegistry()
        self.slots = BoundedSemaphore(generations.settings.search_concurrency)

    @staticmethod
    def display_chunk(conn, did, version, chunk_id):
        chunk = conn.execute(
            "SELECT * FROM chunk WHERE chunk_id=? AND did=? AND version=?", (chunk_id, did, version),
        ).fetchone()
        if chunk is None:
            raise SearchError(404, "not_found")
        blocks = conn.execute(
            "SELECT display FROM block WHERE did=? AND version=? ORDER BY ordinal", (did, version),
        )
        display = "\n".join(block["display"] for block in blocks)
        return dict(chunk), display

    @staticmethod
    def _check_stale_rows(conn, snapshot):
        for cid, gid, _ in snapshot:
            if gid and conn.execute(
                "SELECT 1 FROM revocation r JOIN member m ON m.cid=r.cid AND m.did=r.did "
                "WHERE r.cid=? AND m.gid=? AND (r.version_cutoff IS NULL OR m.version<=r.version_cutoff) LIMIT 1",
                (cid, gid),
            ).fetchone():
                raise SearchError(503, "index_unavailable")

    def search(self, owner, session_id, request) -> dict:
        start = monotonic()
        try:
            query_filter = request.filters
            filters = Filters(tuple(query_filter.formats), tuple(query_filter.sources), tuple(query_filter.languages),
                              query_filter.from_date.isoformat() if query_filter.from_date else None,
                              query_filter.to_date.isoformat() if query_filter.to_date else None,
                              query_filter.added_from.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
                              if query_filter.added_from else None)
            query = parse_query(request.query, any((filters.formats, filters.sources, filters.languages,
                                                   filters.from_date, filters.to_date,
                                                   filters.added_from)))
        except ValueError as error:
            raise SearchError(422, str(error)) from error
        key = (query, filters, request.mode, request.sort, request.top_k, request.query.strip())
        if not self.slots.acquire(blocking=False):
            raise SearchError(429, "search_busy")
        try:
            catalog = self.generations.catalog
            with self.generations.pin(owner, tuple(request.collection_ids)) as snapshot:
                with catalog.read() as conn:
                    self._check_stale_rows(conn, snapshot)
                if request.cursor:
                    trace_id, trace, offset = self.traces.page(request.cursor, session_id, key, snapshot)
                    result = trace.results
                    effective = trace.mode
                else:
                    readers = [self.generations.reader(cid, gid) for cid, gid, _ in snapshot if gid]
                    settings = self.generations.settings
                    if filters.added_from:
                        filters = replace(filters, documents=self._added_since(snapshot, filters.added_from))
                    effective = "keyword"
                    result = None
                    if request.mode != "keyword" and self.semantic is not None and all(gid for _,gid,_ in snapshot):
                        try:
                            vector_hits = self.semantic.rank(readers,query,request.query,filters,settings.candidates)
                            if request.mode == "semantic":
                                result = vector_hits
                            else:
                                lexical_hits = rank(readers,query,filters,budget=settings.candidates,k1=settings.k1,
                                                    b=settings.b,deadline=start+5)
                                result = hybrid(lexical_hits,vector_hits,settings.rrf_k,settings.candidates)
                            effective = request.mode
                        except (OSError, RuntimeError, ValueError, KeyError):
                            result = None
                    if result is None:
                        result = rank(readers, query, filters, budget=settings.candidates, k1=settings.k1,
                                      b=settings.b, deadline=start + 5)
                    if request.sort == "newest":
                        result.sort(key=lambda hit: date.fromisoformat(hit.metadata["published_at"][:10]).toordinal()
                                    if hit.metadata["published_at"] else -1, reverse=True)
                    result = tuple(result)
                    offset = 0
                    trace_id = self.traces.issue(session_id, key, snapshot, result, effective)
                with self.generations.leases.lock, catalog.read() as conn:
                    if self.generations._snapshot(conn, owner, request.collection_ids) != snapshot:
                        raise SearchError(409, "stale_cursor")
                    self._check_stale_rows(conn, snapshot)
                    page = [self._hit(conn, hit, query) for hit in result[offset:offset + request.top_k]]
                next_offset = offset + request.top_k
                next_cursor = self.traces.cursor(trace_id, next_offset) if next_offset < len(result) else None
                return {
                    "search_id": trace_id, "generations": {cid: gid for cid,gid,_ in snapshot}, "requested_mode": request.mode,
                    "effective_mode": effective, "warnings": [] if request.mode == effective else ["vector_unavailable"],
                    "total": len(result), "total_kind": "candidate_pool", "elapsed_ms": round((monotonic()-start)*1000, 2),
                    "next_cursor": next_cursor, "suggestion": None, "items": page,
                }
        except SearchError:
            raise
        except PermissionError as error:
            raise SearchError(404, "not_found") from error
        except LookupError as error:
            if error.args and error.args[0] in {"expired_cursor", "expired_trace"}:
                raise SearchError(410, "expired_cursor") from error
            raise SearchError(404, "not_found") from error
        except ValueError as error:
            if str(error) == "stale_cursor":
                raise SearchError(409, "stale_cursor") from error
            raise SearchError(503, "index_unavailable") from error
        except TimeoutError as error:
            raise SearchError(504, "search_timeout") from error
        except (OSError, RuntimeError) as error:
            raise SearchError(503, "index_unavailable") from error
        finally:
            self.slots.release()

    def _added_since(self, snapshot, moment: str) -> frozenset[str]:
        with self.generations.catalog.read() as conn:
            return frozenset(
                row["did"] for cid, gid, _ in snapshot for row in conn.execute(
                    "SELECT m.did FROM member m JOIN revision r ON (r.did,r.version)=(m.did,m.version) "
                    "WHERE m.cid=? AND m.gid=? AND r.ingested_at>=?", (cid, gid, moment),
                )
            )

    @staticmethod
    def _passage(connection, hit) -> dict:
        """Point a file name match at a passage that can be opened."""
        row = hit.metadata
        if row["seq"] >= 0:
            return row
        for other in hit.evidence:
            if other["seq"] >= 0:
                return other
        first = connection.execute(
            "SELECT chunk_id,seq,location FROM chunk WHERE did=? AND version=? ORDER BY seq LIMIT 1",
            (row["did"], row["version"]),
        ).fetchone()
        return row | dict(first) if first else row

    def _hit(self, connection, hit, query) -> dict:
        row = self._passage(connection, hit)
        did, version, chunk_id = row["did"], row["version"], row["chunk_id"]
        location = json.loads(row["location"])
        if location.get("kind") == "title":
            display, start, end, highlights = row["title"], 0, len(row["title"]), []
        else:
            chunk, source = self.display_chunk(connection, did, version, chunk_id)
            start = chunk["start"]
            end = min(chunk["end"], start + 4096)
            display = source[start:end]
            terms = query.matched_terms
            offsets = expand_spans(json.loads(chunk["span_map"]))
            highlights = []
            for token in tokenize(chunk["normalized_text"], row["format"] == "md"):
                if token.term in terms or token.exact in query.literals or terms.intersection(token.aliases):
                    left, right = display_span(token, offsets)
                    if start <= left < right <= end:
                        highlights.append([left - start, right - start])
        return {
            "cid": hit.cid, "did": did, "version": version, "chunk_id": chunk_id, "title": row["title"],
            "source_label": row["source_label"], "format": row["format"], "published_at": row["published_at"],
            "safe_link": None, "score_kind": hit.score_kind, "score": hit.score, "ranks": hit.ranks,
            "why": ["semantic"] if hit.score_kind == "cosine" else list(hit.ranks) or (["file_name"] if hit.metadata["seq"] < 0 else ["term"]),
            "snippet": display, "highlights": highlights, "location": location, "start": start, "end": end,
        }
