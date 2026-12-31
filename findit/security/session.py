"""Thread-safe, process-local bootstrap and session credentials."""

from dataclasses import dataclass, field, replace
import secrets
from threading import Lock
from time import monotonic
from typing import Callable


COOKIE = "findit_session"
SESSION_SECONDS = 1800
SESSION_MAXIMUM = 12 * 3600
TICKET_SECONDS = 120


def matches(value: str | None, expected: str) -> bool:
    return value is not None and value.isascii() and secrets.compare_digest(value, expected)


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    csrf: str
    expires_at: float = field(compare=False)
    ends_at: float = field(compare=False)


class Sessions:
    def __init__(self, clock: Callable[[], float] = monotonic):
        self._clock = clock
        self._lock = Lock()
        self._ticket: str | None = None
        self._ticket_expires = 0.0
        self._session: Session | None = None

    def issue_ticket(self) -> str:
        with self._lock:
            self._ticket = secrets.token_urlsafe(32)
            self._ticket_expires = self._clock() + TICKET_SECONDS
            return self._ticket

    def exchange(self, ticket: str) -> Session | None:
        with self._lock:
            now = self._clock()
            if self._ticket is None or now >= self._ticket_expires or not matches(ticket, self._ticket):
                return None
            self._ticket = None
            self._session = Session(secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                                    now + SESSION_SECONDS, now + SESSION_MAXIMUM)
            return self._session

    def authenticate(self, token: str | None) -> Session | None:
        with self._lock:
            session = self._session
            now = self._clock()
            if session and now >= session.expires_at:
                self._session = session = None
            if session is None or not matches(token, session.id):
                return None
            # Each authenticated request restarts the idle window, up to the fixed end.
            self._session = replace(session, expires_at=min(now + SESSION_SECONDS, session.ends_at))
            return self._session

    def remaining(self, session: Session) -> int:
        return max(0, int(session.expires_at - self._clock()))

    def invalidate(self, session: Session) -> None:
        with self._lock:
            if self._session == session:
                self._session = None
