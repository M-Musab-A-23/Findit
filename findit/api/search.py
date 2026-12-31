"""Scoped retrieval and evidence preview routes."""

from datetime import date
import json

from findit.search.suggest import complete
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from findit.api.errors import problem
from findit.search.service import SearchError


router = APIRouter(prefix="/api/v1")
Short = Annotated[str, Field(min_length=1, max_length=80)]


MESSAGES = {
    "invalid_query_length": "Enter a search of up to 512 characters.",
    "no_search_words": "Enter at least one word or number to search for.",
    "only_exclusions": "Add a word to search for. A search can't contain only excluded words.",
    "negative_clauses_require_words": "A minus sign can exclude one word at a time, such as -draft.",
    "phrase_limit": "Use up to four quoted phrases of 12 words or fewer.",
    "too_many_words": "Use 32 words or fewer.",
    "search_busy": "Another search is still running. Try again in a moment.",
    "search_timeout": "This search took too long. Try more specific words.",
    "stale_cursor": "Your documents changed. Run the search again.",
    "expired_cursor": "These results have expired. Run the search again.",
    "not_found": "This collection is no longer available.",
}


class FiltersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    formats: list[Short] = Field(default_factory=list, max_length=16)
    sources: list[Short] = Field(default_factory=list, max_length=16)
    languages: list[Short] = Field(default_factory=list, max_length=16)
    from_date: date | None = Field(None, alias="from")
    to_date: date | None = Field(None, alias="to")
    added_from: AwareDatetime | None = None

    @model_validator(mode="after")
    def date_range(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("The date range is reversed")
        return self


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=512)
    collection_ids: list[Short] = Field(min_length=1, max_length=8)
    mode: Literal["keyword", "semantic", "hybrid"] = "keyword"
    filters: FiltersRequest = Field(default_factory=FiltersRequest)
    sort: Literal["relevance", "newest"] = "relevance"
    top_k: int = Field(default=10, ge=1, le=50, strict=True)
    cursor: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def collection_scope(self):
        if len(set(self.collection_ids)) != len(self.collection_ids):
            raise ValueError("Select unique collections")
        return self


@router.post("/search")
async def search(request: Request, query: SearchRequest):
    searcher = request.app.state.searcher
    if searcher is None:
        return problem(request, 503, "index_unavailable", "The search index is unavailable.", True)
    try:
        response = await run_in_threadpool(searcher.search, request.app.state.owner, request.state.session.id, query)
        return {"request_id": request.state.request_id, **response}
    except SearchError as error:
        response = problem(request, error.status, error.code,
                           MESSAGES.get(error.code, "Search could not complete."), error.status >= 500)
        if error.status == 429:
            response.headers["Retry-After"] = "1"
        return response


class AutocompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection_ids: list[Short] = Field(min_length=1, max_length=8)
    prefix: str = Field(min_length=2, max_length=64)
    limit: int = Field(5, ge=1, le=8, strict=True)
    filters: FiltersRequest = Field(default_factory=FiltersRequest)


@router.post("/autocomplete")
def autocomplete(request: Request, query: AutocompleteRequest):
    service = request.app.state.searcher
    if service is None:
        return problem(request, 503, "index_unavailable", "The index is unavailable.", True)
    owner = request.app.state.owner
    if len(set(query.collection_ids)) != len(query.collection_ids):
        return problem(request, 422, "invalid_scope", "Select unique collections.")
    try:
        with service.generations.pin(owner, tuple(query.collection_ids)) as snapshot:
            with service.generations.catalog.read() as conn:
                service._check_stale_rows(conn, snapshot)
                eligible = [(cid,gid) for cid,gid,_ in snapshot if gid]
            if any(query.filters.model_dump(exclude_defaults=True).values()):
                return {"items":[]}
            names = complete([service.generations.reader(cid,gid) for cid,gid in eligible], query.prefix, query.limit)
            if service.generations.snapshot(owner, tuple(query.collection_ids)) != snapshot:
                return problem(request, 409, "stale_cursor", "The index changed. Try again.")
            return {"items":[{"text":name,"kind":"term"} for name in names]}
    except LookupError:
        return problem(request, 404, "not_found", "A collection is unavailable.")
    except (SearchError, OSError, RuntimeError, ValueError):
        return problem(request, 503, "index_unavailable", "The index is unavailable.", True)


def _document(conn, did, gid, version, owner):
    return conn.execute(
        """SELECT m.cid,r.title,r.format,r.source_label FROM member m
           JOIN collection c ON c.cid=m.cid AND c.active_gid=m.gid
           JOIN revision r ON r.did=m.did AND r.version=m.version
           WHERE c.owner=? AND c.state='active' AND m.did=? AND m.gid=? AND m.version=? AND m.deleted=0
           AND NOT EXISTS (SELECT 1 FROM revocation x WHERE x.cid=m.cid AND x.did=m.did
                          AND (x.version_cutoff IS NULL OR m.version<=x.version_cutoff))""",
        (owner,did,gid,version),
    ).fetchone()


@router.get("/documents/{did}")
def document(request: Request, did: Short, gid: Short, version: int = Query(ge=1)):
    catalog = request.app.state.catalog
    if catalog is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    with catalog.read() as conn:
        row = _document(conn, did, gid, version, request.app.state.owner)
        if not row:
            return problem(request, 404, "not_found", "The document is unavailable.")
        chunks = conn.execute("SELECT chunk_id FROM chunk WHERE did=? AND version=? ORDER BY seq LIMIT 50", (did,version))
        return dict(row) | {"did": did, "version": version, "safe_link": None, "original": "local_copy",
                            "chunks": [chunk[0] for chunk in chunks], "next_cursor": None}


@router.get("/chunks/{chunk_id}")
def chunk(request: Request, chunk_id: Short, gid: Short, version: int = Query(ge=1),
                offset: int | None = Query(None, ge=0)):
    catalog = request.app.state.catalog
    searcher = request.app.state.searcher
    if catalog is None or searcher is None:
        return problem(request, 503, "catalog_unavailable", "The catalog is unavailable.", True)
    with catalog.read() as conn:
        row = conn.execute("SELECT did FROM chunk WHERE chunk_id=? AND version=?", (chunk_id,version)).fetchone()
        if not row or not _document(conn, row["did"], gid, version, request.app.state.owner):
            return problem(request, 404, "not_found", "The passage is unavailable.")
        chunk, source = searcher.display_chunk(conn, row["did"], version, chunk_id)
        start = chunk["start"] if offset is None else offset
        if not chunk["start"] <= start < chunk["end"]:
            return problem(request, 422, "invalid_offset", "The offset is outside the passage.")
        end = min(chunk["end"],start+4096)
        return {"chunk_id": chunk_id, "did": row["did"], "version": version, "display": source[start:end],
                "start": start, "end": end, "location": json.loads(chunk["location"]), "highlights": []}
