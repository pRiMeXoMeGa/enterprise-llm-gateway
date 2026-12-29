"""Change protection: a reply with one record carries its ETag; a change must send it back in If-Match.

If someone else changed the record in between, the ETag no longer matches and the change is refused, so
nobody overwrites a change they have not seen. Compare inside the same transaction, with the row locked.
"""

import hashlib
import hmac
import json
from collections.abc import Mapping
from typing import Any

from llm_shared.errors import ApiError


def etag_of(record: Mapping[str, Any]) -> str:
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return '"' + hashlib.sha256(text.encode()).hexdigest()[:32] + '"'


def require_match(if_match: str | None, current: Mapping[str, Any]) -> None:
    if not if_match:
        raise ApiError(
            428, "if_match_required", "Send the ETag you read in an If-Match header with this change.", param="If-Match"
        )
    # A strong comparison: a weak ETag (W/...) or "*" never matches.
    if not hmac.compare_digest(if_match.strip(), etag_of(current)):
        raise ApiError(
            412,
            "changed_by_someone_else",
            "Someone else changed this record after you read it. Read it again, then make your change.",
            param="If-Match",
        )
