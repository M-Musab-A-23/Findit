"""Snapshot leases for immutable generation readers within one process."""

from collections import Counter
from contextlib import contextmanager
from threading import RLock


class GenerationLeases:
    def __init__(self):
        self.lock = RLock()
        self._references = Counter()

    @contextmanager
    def pin(self, read_pointers):
        with self.lock:
            snapshot = tuple(read_pointers())
            pairs = [(cid, gid) for cid, gid, _ in snapshot]
            self._references.update(pairs)
        try:
            yield snapshot
        finally:
            with self.lock:
                for pair in pairs:
                    self._references[pair] -= 1
                    if not self._references[pair]:
                        del self._references[pair]

    def referenced(self, cid: str, gid: str) -> bool:
        with self.lock:
            return bool(self._references[cid, gid])
