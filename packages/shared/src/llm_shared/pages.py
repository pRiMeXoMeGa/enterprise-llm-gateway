"""Pages of results: `limit` rows at a time, and a `cursor` that points after the last row shown.

The cursor is the sort values of the last row, packed into text. Changing it by hand moves only the starting
point: row-level security still decides what can be seen.
"""

import base64
import binascii
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Query

from llm_shared.errors import ApiError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="How many rows to return.")]
Cursor = Annotated[str | None, Query(max_length=1000, description="next_cursor from the page before.")]

type Key = list[str | int | None]

INVALID_CURSOR = ApiError(
    400, "invalid_cursor", "The cursor is not valid. Start again from the first page.", param="cursor"
)


def encode_cursor(key: Key) -> str:
    text = json.dumps(key, separators=(",", ":"))
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, size: int) -> Key | None:
    """The sort values packed in the cursor, or None for the first page. size is how many values it must hold."""
    if cursor is None:
        return None
    try:
        key = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except binascii.Error, ValueError:
        key = None
    if not isinstance(key, list) or len(key) != size or not all(isinstance(v, str | int | None) for v in key):
        raise INVALID_CURSOR
    return key


def cursor_id(value: str | int | None) -> str:
    """A value of a cursor that must be an ID, as the database would refuse anything else."""
    try:
        return str(UUID(value)) if isinstance(value, str) else str(UUID(""))
    except ValueError:
        raise INVALID_CURSOR from None


def cursor_time(value: str | int | None) -> str:
    """A date or a moment in a cursor, checked before the database reads it."""
    if isinstance(value, str):
        for parse in (datetime.fromisoformat, date.fromisoformat):
            try:
                return parse(value).isoformat()
            except ValueError:
                pass
    raise INVALID_CURSOR


def cursor_number(value: str | int | None) -> int:
    """A position in a cursor: a whole number the database can hold, from 1 on."""
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value < 2**63:
        raise INVALID_CURSOR
    return value


def cursor_text(value: str | int | None) -> str:
    if not isinstance(value, str):
        raise INVALID_CURSOR
    return value


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None

    def body(self, show: Callable[[T], Any] = lambda item: item) -> dict[str, Any]:
        return {"items": [show(i) for i in self.items], "next_cursor": self.next_cursor}


def page[T](rows: Sequence[T], limit: int, key: Callable[[T], Key]) -> Page[T]:
    """rows must hold up to limit + 1 rows, in order: the extra row only shows that another page exists."""
    if len(rows) <= limit:
        return Page(list(rows), None)
    shown = list(rows[:limit])
    return Page(shown, encode_cursor(key(shown[-1])))
