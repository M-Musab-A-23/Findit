"""Opaque list cursors. A cursor only marks a position; every query applies its own scope."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
import json


def encode(kind: str, key: list) -> str:
    return urlsafe_b64encode(json.dumps([kind, *key], ensure_ascii=False).encode()).decode().rstrip("=")


def decode(kind: str, cursor: str | None, size: int) -> list | None:
    """Return the last key of the previous page, or raise ValueError for a foreign cursor."""
    if cursor is None:
        return None
    try:
        value = json.loads(urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, UnicodeError) as error:
        raise ValueError("invalid_cursor") from error
    if (not isinstance(value, list) or len(value) != size + 1 or value[0] != kind
            or not all(isinstance(part, str) for part in value)):
        raise ValueError("invalid_cursor")
    return value[1:]


def page(kind: str, rows: list, limit: int, key) -> tuple[list, str | None]:
    """Split a query made with limit + 1 into one page and the cursor for the next."""
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, encode(kind, key(rows[-1])) if more else None
