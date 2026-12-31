"""Authorize an evidence packet, abstain safely and optionally validate a local draft."""

from threading import Event, Lock
from time import monotonic
from typing import Protocol

from findit.answers.prompt import messages
from findit.answers.select import conflict, pick
from findit.answers.validate import validated_claims
from findit.search.service import SearchError


class Generator(Protocol):
    def generate(self, messages: list[dict], *, deadline: float, cancelled: Event) -> str:
        ...


class Answers:
    def __init__(self, searcher, generator: Generator | None = None):
        self.searcher = searcher
        self.generator = generator
        self._lock = Lock()
        self._active = None

    def cancel(self, session_id, request_id) -> bool:
        with self._lock:
            if self._active is None or self._active[:2]!=(session_id,request_id):
                return False
            self._active[2].set()
            return True

    def answer(self, owner, session_id, request_id, search_id):
        cancelled = Event()
        deadline = monotonic()+15
        with self._lock:
            if self._active is not None:
                raise SearchError(429,"answer_busy")
            self._active = (session_id,request_id,cancelled)
        try:
            try:
                trace = self.searcher.traces.trace(search_id,session_id)
            except LookupError as error:
                raise SearchError(410,"expired_trace") from error
            except PermissionError as error:
                raise SearchError(404,"not_found") from error
            ids = tuple(row[0] for row in trace.snapshot)
            generations = self.searcher.generations
            with generations.pin(owner,ids) as current:
                if current!=trace.snapshot:
                    raise SearchError(409,"stale_cursor")
                with generations.catalog.read() as conn:
                    self.searcher._check_stale_rows(conn,current)
                    citations = pick(self.searcher,conn,search_id,trace.results,trace.key[0])
                claims,warnings = [],[]
                if not citations:
                    state = "insufficient"
                elif conflict(citations):
                    state = "conflict"
                elif self.generator is None:
                    state = "source_only"
                    warnings.append("generator_unavailable")
                else:
                    try:
                        raw = self.generator.generate(messages(trace.key[-1],citations),deadline=deadline,cancelled=cancelled)
                        if monotonic() >= deadline:
                            raise TimeoutError("generation_timeout")
                        state,claims = validated_claims(raw,citations)
                    except (ValueError,TimeoutError,OSError,RuntimeError):
                        state,claims = "source_only",[]
                        warnings.append("unsupported_or_unavailable_draft")
                if cancelled.is_set():
                    state,claims,citations = "cancelled",[],[]
                if generations.snapshot(owner,ids)!=trace.snapshot:
                    raise SearchError(409,"stale_cursor")
                with generations.catalog.read() as conn:
                    self.searcher._check_stale_rows(conn,current)
                return {"request_id":request_id,"search_id":search_id,"state":state,"citations":citations,
                        "claims":claims,"source_count":len({x["did"] for x in citations}),"warnings":warnings}
        except LookupError as error:
            raise SearchError(404,"not_found") from error
        except RuntimeError as error:
            raise SearchError(503,"index_unavailable") from error
        finally:
            with self._lock:
                self._active = None
