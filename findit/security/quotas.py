"""Small bounded rolling quotas for authenticated local sessions."""

from collections import OrderedDict, deque
from threading import Lock
from time import monotonic


class Quotas:
    LIMITS = {"/api/v1/search": 60, "/api/v1/autocomplete": 120, "/api/v1/answers": 6,
              "/api/v1/files/search": 240, "/api/v1/files/find": 240}

    def __init__(self, clock=monotonic):
        self.clock = clock
        self._lock = Lock()
        self._buckets = OrderedDict()

    def allow(self, session_id, path):
        limit = self.LIMITS.get(path)
        if not limit:
            return True
        with self._lock:
            now = self.clock()
            key = (session_id,path)
            bucket = self._buckets.setdefault(key, deque())
            self._buckets.move_to_end(key)
            while len(self._buckets)>24:
                self._buckets.popitem(last=False)
            while bucket and bucket[0] <= now-60:
                bucket.popleft()
            if len(bucket)>=limit:
                return False
            bucket.append(now)
            return True

    def clear(self, session_id):
        with self._lock:
            for key in tuple(self._buckets):
                if key[0]==session_id:
                    del self._buckets[key]
