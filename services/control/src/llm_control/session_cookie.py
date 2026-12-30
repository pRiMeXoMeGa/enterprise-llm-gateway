"""The session cookie: a small signed token that names the session and lasts 10 minutes.

It is checked without the database, so a session ended elsewhere stays usable until its token runs out, at most
one access period. Step 1.06 adds renewal with a refresh token that works once.
"""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from uuid import UUID

from pydantic import SecretStr

COOKIE = "__Host-session"  # __Host-: only over HTTPS, for this exact host, for the whole site
ACCESS_SECONDS = 600
_VERSION = "v1"


@dataclass(frozen=True)
class SessionToken:
    session_id: UUID
    user_id: UUID
    expires_at: int  # seconds since 1970


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(key: SecretStr, payload: str) -> str:
    return _b64(hmac.new(key.get_secret_value().encode(), f"{_VERSION}.{payload}".encode(), hashlib.sha256).digest())


def issue(key: SecretStr, session_id: UUID, user_id: UUID, now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + ACCESS_SECONDS)
    payload = _b64(json.dumps({"s": str(session_id), "u": str(user_id), "e": expires}).encode())
    return f"{_VERSION}.{payload}.{_mac(key, payload)}"


def read(key: SecretStr, token: str | None, now: float | None = None) -> SessionToken | None:
    """The session the token names, or None when it is missing, changed, made with another key or too old."""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != _VERSION or not hmac.compare_digest(parts[2], _mac(key, parts[1])):
        return None
    try:
        data = json.loads(_unb64(parts[1]))
        found = SessionToken(UUID(data["s"]), UUID(data["u"]), int(data["e"]))
    except ValueError, KeyError, TypeError:
        return None
    return found if found.expires_at > (now if now is not None else time.time()) else None
