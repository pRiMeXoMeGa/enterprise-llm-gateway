"""Codes from an authenticator app (TOTP, RFC 6238 on top of RFC 4226), made with Python's own tools.

The app and Control share a random secret. Every 30 seconds both make a 6-digit code from it and the time. A code
is accepted for its own 30 seconds and the ones just before and after, so a clock that is a little off still works,
but never for a time step that was already used: the same code never works twice.

Recovery codes are for a lost phone: ten of them, each usable once.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
SECRET_BYTES = 20  # 160 bits, as RFC 4226 recommends
RECOVERY_CODES = 10
_RECOVERY_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # without 0, 1, i, l and o, which look alike


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_BYTES)


def step_at(seconds: float) -> int:
    return int(seconds // STEP_SECONDS)


def code(secret: bytes, step: int, digits: int = DIGITS) -> str:
    mac = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()  # SHA-1 is what every app supports
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def matching_step(secret: bytes, given: str, last_step: int | None, now: float | None = None) -> int | None:
    """The time step of the given code, or None. Steps up to last_step were used already and never match."""
    given = given.replace(" ", "")
    if len(given) != DIGITS or not (given.isascii() and given.isdigit()):
        return None
    current = step_at(time.time() if now is None else now)
    found = None
    for step in (current - 1, current, current + 1):  # all three are checked, so the time taken shows nothing
        if hmac.compare_digest(code(secret, step), given) and (last_step is None or step > last_step):
            found = step
    return found


def setup_address(secret: bytes, account: str, issuer: str) -> str:
    """The address an app reads, usually from a QR code. The secret is in it, so it is shown once only."""
    query = {
        "secret": base64.b32encode(secret).decode().rstrip("="),
        "issuer": issuer,
        "algorithm": "SHA1",
        "digits": DIGITS,
        "period": STEP_SECONDS,
    }
    return f"otpauth://totp/{quote(f'{issuer}:{account}')}?{urlencode(query, quote_via=quote)}"


def new_recovery_codes() -> list[str]:
    """Ten codes such as k7m2p-x9qrt, shown once. Each has about 50 bits of chance."""
    codes: set[str] = set()
    while len(codes) < RECOVERY_CODES:
        text = "".join(secrets.choice(_RECOVERY_LETTERS) for _ in range(10))
        codes.add(f"{text[:5]}-{text[5:]}")
    return sorted(codes)


def normal_recovery_code(given: str) -> str:
    """The same code, however it was typed: capitals, spaces and hyphens do not matter."""
    return "".join(c for c in given.lower() if c not in " -")
