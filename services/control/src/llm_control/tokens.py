"""The secret tokens of links sent by mail: only their fingerprint is stored, and every refusal looks the same."""

import hashlib

from llm_shared.errors import ApiError

LINK_REFUSED = ApiError(
    400, "link_not_valid", "This link has expired or was already used. Ask for a new one.", param="token"
)


def fingerprint(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
