"""Sign-ins waiting for their second step, for 5 minutes, in Valkey.

After a right password, a person with a second step gets no session yet: a random token in a cookie of its own,
which only finishSecondFactor accepts. Valkey keeps who it is for, under the token's fingerprint. The same goes for
a Microsoft sign-in whose token does not say a second step was used, by someone with an app here.
"""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from redis.asyncio import Redis

WAITS_SECONDS = 300


type Method = Literal["password", "microsoft"]


@dataclass(frozen=True)
class Waiting:
    user_id: UUID
    password_set_at: datetime | None  # None after Microsoft, where no password was used
    device: str | None
    seconds_left: int
    method: Method = "password"


def _value(user_id: UUID, password_set_at: datetime | None, device: str | None, method: Method) -> str:
    return json.dumps(
        {"u": str(user_id), "p": password_set_at.isoformat() if password_set_at else None, "d": device, "m": method}
    )


def _key(token: str) -> str:
    return "auth:second-step:" + hashlib.sha256(token.encode()).hexdigest()


class PendingSignIns:
    """A waiting sign-in is taken out while its code is checked, so two requests can never both finish it."""

    def __init__(self, store: Redis) -> None:
        self._store = store

    async def start(
        self, user_id: UUID, password_set_at: datetime | None, device: str | None, method: Method = "password"
    ) -> str:
        token = secrets.token_urlsafe(32)
        await self._store.set(_key(token), _value(user_id, password_set_at, device, method), ex=WAITS_SECONDS)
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
        password_set_at = datetime.fromisoformat(data["p"]) if data["p"] else None
        return Waiting(UUID(data["u"]), password_set_at, data["d"], max(1, int(left)), data.get("m", "password"))

    async def give_back(self, token: str, waiting: Waiting) -> None:
        """After a wrong code: the same waiting sign-in, for the time it had left."""
        value = _value(waiting.user_id, waiting.password_set_at, waiting.device, waiting.method)
        await self._store.set(_key(token), value, ex=waiting.seconds_left, nx=True)
