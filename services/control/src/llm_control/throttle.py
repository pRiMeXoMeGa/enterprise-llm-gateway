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

    async def _lock(self, kind: str, key: str) -> None:
        """Locks, and starts the count again for the time after the lock."""
        await self._store.set(f"auth:lock:{kind}:{key}", 1, ex=self._l.sign_in_lock_minutes * 60, nx=True)
        await self._store.delete(f"auth:tries:{kind}:{key}")

    async def _check_locks(self, account: str, ip: str) -> None:
        if left := await self._lock_left(f"auth:lock:account:{account}", f"auth:lock:address:{ip}"):
            raise Locked(left)

    async def start_sign_in(self, email: str, ip: str) -> int:
        """Counts a try before its password is checked, and returns which try it is for the account.

        Counting first means that tries sent at the same moment cannot all pass a check made before any of them
        was counted. Raises Locked while the account or the IP address is locked, or when this try is one too many.
        """
        account = _fingerprint(email)
        await self._check_locks(account, ip)  # tries made while locked are not counted
        tries = await self._count(f"auth:tries:account:{account}")
        from_address = await self._count(f"auth:tries:address:{ip}")
        if tries > self._l.sign_in_lock_after or from_address > self._l.sign_in_address_limit:
            # The last allowed try is still being checked, and locks when it turns out wrong.
            raise Locked(self._l.sign_in_lock_minutes * 60)
        return tries

    async def wrong_password(self, email: str, ip: str, tries: int) -> float:
        """The try was wrong. Locks once the last allowed try is used, and returns how long the answer waits."""
        if tries >= self._l.sign_in_lock_after:
            await self._lock("account", _fingerprint(email))
        if int(await self._store.get(f"auth:tries:address:{ip}") or 0) >= self._l.sign_in_address_limit:
            await self._lock("address", ip)
        if tries < self._l.sign_in_slow_after:
            return 0.0
        return float(min(tries - self._l.sign_in_slow_after + 1, self._l.sign_in_slowest_seconds))

    async def signed_in(self, email: str, ip: str) -> None:
        """A right password: the account starts again from zero, and the try does not count for the IP address."""
        await self._store.delete(f"auth:tries:account:{_fingerprint(email)}")
        if int(await self._store.get(f"auth:tries:address:{ip}") or 0) > 0:
            await self._store.decr(f"auth:tries:address:{ip}")

    # Codes of the second step are counted like passwords, by person and by IP address, with the same limits.

    async def start_code(self, user_id: object, ip: str) -> int:
        return await self.start_sign_in(f"second-step:{user_id}", ip)

    async def wrong_code(self, user_id: object, ip: str, tries: int) -> float:
        return await self.wrong_password(f"second-step:{user_id}", ip, tries)

    async def right_code(self, user_id: object, ip: str) -> None:
        await self.signed_in(f"second-step:{user_id}", ip)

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
