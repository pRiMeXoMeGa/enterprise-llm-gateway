"""The two cookies of a session. Both are HttpOnly, so page scripts cannot read them, and Secure.

- __Host-session: a small signed token that names the session and lasts 10 minutes. Every signed-in request
  also checks in the database that the session is still open (sessions.py).
- __Host-second-step: a sign-in waiting for its second step, for 5 minutes (pending_sign_in.py).
- __Secure-refresh: the renewal token. The browser sends it only to the renewal address, never from another
  website (SameSite=Strict), so it travels as little as possible.
"""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import SecretStr
from starlette.responses import Response

COOKIE = "__Host-session"  # __Host-: only over HTTPS, for this exact host, for the whole site
RENEWAL_COOKIE = "__Secure-refresh"  # __Secure-: only over HTTPS; a path of its own, so not __Host-
RENEWAL_PATH = "/api/v1/auth/refresh"
SECOND_STEP_COOKIE = "__Host-second-step"  # a sign-in waiting for its code, for 5 minutes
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


def set_cookies(
    response: Response, key: SecretStr, session_id: UUID, user_id: UUID, renewal: str, renewal_expires: datetime
) -> None:
    response.set_cookie(
        COOKIE,
        issue(key, session_id, user_id),
        max_age=ACCESS_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        RENEWAL_COOKIE,
        renewal,
        max_age=max(0, int((renewal_expires - datetime.now(UTC)).total_seconds())),
        path=RENEWAL_PATH,
        secure=True,
        httponly=True,
        samesite="strict",
    )


def clear_cookies(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie(RENEWAL_COOKIE, path=RENEWAL_PATH, secure=True, httponly=True, samesite="strict")


def set_second_step_cookie(response: Response, token: str, seconds: int) -> None:
    response.set_cookie(
        SECOND_STEP_COOKIE, token, max_age=seconds, path="/", secure=True, httponly=True, samesite="strict"
    )


def clear_second_step_cookie(response: Response) -> None:
    response.delete_cookie(SECOND_STEP_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
