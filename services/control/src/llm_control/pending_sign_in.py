"""Sign-ins waiting for their second step, for 5 minutes, in Valkey.

After a right password, a person with a second step gets no session yet: a random token in a cookie of its own,
which only finishSecondFactor accepts. Valkey keeps who it is for, under the token's fingerprint.
"""

import hashlib
import json
import secrets
from dataclasses import dataclass
from uuid import UUID

from redis.asyncio import Redis

WAITS_SECONDS = 300


@dataclass(frozen=True)
class Waiting:
    user_id: UUID
    device: str | None


def _key(token: str) -> str:
    return "auth:second-step:" + hashlib.sha256(token.encode()).hexdigest()


class PendingSignIns:
    def __init__(self, store: Redis) -> None:
        self._store = store

    async def start(self, user_id: UUID, device: str | None) -> str:
        token = secrets.token_urlsafe(32)
        await self._store.set(_key(token), json.dumps({"u": str(user_id), "d": device}), ex=WAITS_SECONDS)
        return token

    async def find(self, token: str | None) -> Waiting | None:
        if not token or len(token) > 200:
            return None
        found = await self._store.get(_key(token))
        if found is None:
            return None
        data = json.loads(found)
        return Waiting(UUID(data["u"]), data["d"])

    async def finish(self, token: str) -> None:
        await self._store.delete(_key(token))
