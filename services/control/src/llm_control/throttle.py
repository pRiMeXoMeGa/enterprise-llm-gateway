"""Slows down and briefly locks repeated wrong passwords, by account and by IP address.

Counts are kept in Valkey, under a fingerprint of the address, and addresses without an account are counted the
same way, so a lock never shows whether an account exists. Mails to one address are limited too, without saying so.
"""

import hashlib

from pydantic import BaseModel, Field
from redis.asyncio import Redis


class LimitSettings(BaseModel, frozen=True):
    # From this wrong try on, within the window, each answer waits one second longer, up to sign_in_slowest_seconds.
    sign_in_slow_after: int = Field(3, ge=1)
    sign_in_slowest_seconds: int = Field(5, ge=0, le=30)
    # This many wrong tries lock the account for sign_in_lock_minutes.
    sign_in_lock_after: int = Field(10, ge=2)
    sign_in_lock_minutes: int = Field(15, ge=1, le=1440)
    # This many wrong tries from one IP address, for any accounts, refuse that address for sign_in_lock_minutes.
    sign_in_address_limit: int = Field(50, ge=2)
    sign_in_window_minutes: int = Field(15, ge=1, le=1440)
    # Sign-up and reset mails to one address within the window. More are not sent, and nobody is told.
    mails_per_address: int = Field(3, ge=1)
    # Sign-up and reset requests from one IP address within the window, before it is refused.
    requests_per_address: int = Field(20, ge=1)
    # Sign-up, sign-in and reset answers never come sooner than this, whether or not the account exists.
    public_answer_seconds: float = Field(0.5, ge=0, le=5)


class Locked(Exception):
    def __init__(self, seconds: int) -> None:
        super().__init__(f"Locked for {seconds} seconds")
        self.seconds = seconds


def _fingerprint(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


class Throttle:
    def __init__(self, store: Redis, limits: LimitSettings) -> None:
        self._store = store
        self._l = limits

    async def _count(self, key: str) -> int:
        async with self._store.pipeline(transaction=True) as p:
            p.incr(key)
            p.expire(key, self._l.sign_in_window_minutes * 60, nx=True)
            count, _ = await p.execute()
        return int(count)

    async def _lock_left(self, *keys: str) -> int:
        left = [int(await self._store.ttl(k)) for k in keys]
        return max([0, *left])

    async def check_sign_in(self, email: str, ip: str) -> None:
        """Raises Locked while the account or the address is locked."""
        if left := await self._lock_left(f"auth:lock:account:{_fingerprint(email)}", f"auth:lock:address:{ip}"):
            raise Locked(left)

    async def wrong_password(self, email: str, ip: str) -> float:
        """Counts a wrong try. Returns how many extra seconds the answer waits."""
        account, address = _fingerprint(email), ip
        tries = await self._count(f"auth:tries:account:{account}")
        from_address = await self._count(f"auth:tries:address:{address}")
        lock = self._l.sign_in_lock_minutes * 60
        if tries >= self._l.sign_in_lock_after:
            await self._store.set(f"auth:lock:account:{account}", 1, ex=lock)
            await self._store.delete(f"auth:tries:account:{account}")
        if from_address >= self._l.sign_in_address_limit:
            await self._store.set(f"auth:lock:address:{address}", 1, ex=lock)
            await self._store.delete(f"auth:tries:address:{address}")
        if tries < self._l.sign_in_slow_after:
            return 0.0
        return float(min(tries - self._l.sign_in_slow_after + 1, self._l.sign_in_slowest_seconds))

    async def signed_in(self, email: str) -> None:
        await self._store.delete(f"auth:tries:account:{_fingerprint(email)}")

    async def password_reset(self, email: str) -> None:
        """A new password ends the lock: the person proved they can read the mail."""
        account = _fingerprint(email)
        await self._store.delete(f"auth:tries:account:{account}", f"auth:lock:account:{account}")

    async def check_request(self, ip: str) -> None:
        """For sign-up and reset requests: raises Locked when one address asks too often."""
        if await self._count(f"auth:requests:address:{ip}") > self._l.requests_per_address:
            raise Locked(int(await self._store.ttl(f"auth:requests:address:{ip}")) or 60)

    async def may_mail(self, email: str) -> bool:
        return await self._count(f"auth:mails:account:{_fingerprint(email)}") <= self._l.mails_per_address
