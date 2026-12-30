"""Sign-ins waiting for their second step, for 5 minutes, in Valkey.

After a right password, a person with a second step gets no session yet: a random token in a cookie of its own,
which only finishSecondFactor accepts. Valkey keeps who it is for, under the token's fingerprint.
"""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis

WAITS_SECONDS = 300


@dataclass(frozen=True)
class Waiting:
    user_id: UUID
    password_set_at: datetime
    device: str | None
    seconds_left: int


def _key(token: str) -> str:
    return "auth:second-step:" + hashlib.sha256(token.encode()).hexdigest()


class PendingSignIns:
    """A waiting sign-in is taken out while its code is checked, so two requests can never both finish it."""

    def __init__(self, store: Redis) -> None:
        self._store = store

    async def start(self, user_id: UUID, password_set_at: datetime, device: str | None) -> str:
        token = secrets.token_urlsafe(32)
        value = {"u": str(user_id), "p": password_set_at.isoformat(), "d": device}
        await self._store.set(_key(token), json.dumps(value), ex=WAITS_SECONDS)
        return token

    async def take(self, token: str | None) -> Waiting | None:
        """Removes the waiting sign-in and returns it, or None. Only one request at a time gets it."""
        if not token or len(token) > 200:
            return None
        async with self._store.pipeline(transaction=True) as p:
            p.ttl(_key(token))
            p.getdel(_key(token))
            left, found = await p.execute()
        if found is None:
            return None
        data = json.loads(found)
        return Waiting(UUID(data["u"]), datetime.fromisoformat(data["p"]), data["d"], max(1, int(left)))

    async def give_back(self, token: str, waiting: Waiting) -> None:
        """After a wrong code: the same waiting sign-in, for the time it had left."""
        value = {"u": str(waiting.user_id), "p": waiting.password_set_at.isoformat(), "d": waiting.device}
        await self._store.set(_key(token), json.dumps(value), ex=waiting.seconds_left, nx=True)
