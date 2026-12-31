"""Provider secrets in the Gateway's memory: each is read from the store once, then kept for at most 5 minutes.

So a call does not wait for the store, and a secret that was switched off or changed stops being used within
5 minutes, without a restart. That is shorter than the 10 minutes an old secret stays readable after a change
of secret, so a running call never loses its secret halfway.
"""

import threading
import time
from collections.abc import Callable

from pydantic import SecretStr

from llm_shared.secret_store import SecretRef, Store

LONGEST = 300  # seconds


class SecretCache:
    def __init__(self, store: Store, *, seconds: int = LONGEST, clock: Callable[[], float] = time.monotonic) -> None:
        if not 0 < seconds <= LONGEST:
            raise ValueError(f"A secret is kept for at most {LONGEST} seconds.")
        self._store, self._seconds, self._clock = store, seconds, clock
        self._kept: dict[SecretRef, tuple[float, SecretStr]] = {}
        self._lock = threading.Lock()

    def get(self, ref: SecretRef) -> SecretStr:
        """The secret, from memory while it is younger than the limit, else from the store. A secret the store
        refuses is forgotten at once, and the refusal is raised."""
        now = self._clock()
        with self._lock:
            kept = self._kept.get(ref)
            if kept is not None and now - kept[0] < self._seconds:
                return kept[1]
            self._kept.pop(ref, None)
        value = self._store.get(ref)
        with self._lock:
            self._kept[ref] = (now, value)
        return value

    def __repr__(self) -> str:
        return f"SecretCache({len(self._kept)} secrets, kept for at most {self._seconds} seconds)"
