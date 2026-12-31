"""Session-local, expiring snapshots for cursors and future evidence requests."""

from collections import OrderedDict
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import RLock
from time import monotonic
from typing import Callable


@dataclass(frozen=True, slots=True)
class Trace:
    owner: str
    key: tuple
    snapshot: tuple
    results: tuple
    expires: float
    mode: str = "keyword"


class TraceRegistry:
    def __init__(self, clock: Callable[[], float] = monotonic, limit: int = 128):
        self.clock = clock
        self.limit = limit
        self._traces: OrderedDict[str, Trace] = OrderedDict()
        self._cursors: OrderedDict[str, tuple[str, int]] = OrderedDict()
        self._lock = RLock()

    def issue(self, owner: str, key: tuple, snapshot: tuple, results: tuple, mode: str = "keyword") -> str:
        with self._lock:
            trace_id = token_urlsafe(24)
            self._traces[trace_id] = Trace(owner, key, snapshot, results, self.clock() + 300, mode)
            if len(self._traces) > self.limit:
                self._traces.popitem(last=False)
            return trace_id

    def trace(self, trace_id: str, owner: str) -> Trace:
        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None or trace.expires <= self.clock():
                self._traces.pop(trace_id, None)
                raise LookupError("expired_trace")
            if trace.owner != owner:
                raise PermissionError("invisible_trace")
            self._traces.move_to_end(trace_id)
            return trace

    def cursor(self, trace_id: str, offset: int) -> str:
        with self._lock:
            cursor = token_urlsafe(24)
            self._cursors[cursor] = (trace_id, offset)
            if len(self._cursors) > self.limit * 4:
                self._cursors.popitem(last=False)
            return cursor

    def page(self, cursor: str, owner: str, key: tuple, snapshot: tuple) -> tuple[str, Trace, int]:
        with self._lock:
            position = self._cursors.get(cursor)
            if position is None:
                raise LookupError("expired_cursor")
            trace_id, index = position
            trace = self.trace(trace_id, owner)
            if trace.key != key or trace.snapshot != snapshot:
                raise ValueError("stale_cursor")
            self._cursors.move_to_end(cursor)
            return trace_id, trace, index

    def invalidate(self, owner: str) -> None:
        with self._lock:
            for key in tuple(self._traces):
                if self._traces[key].owner == owner:
                    del self._traces[key]
