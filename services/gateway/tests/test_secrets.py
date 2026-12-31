"""The Gateway keeps a secret in memory for at most 5 minutes, then reads it from the store again."""

import pytest
from pydantic import SecretStr

from llm_gateway.secrets import LONGEST, SecretCache
from llm_shared.secret_store import LocalSecretStore, SecretDisabled, new_key


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def store(tmp_path) -> LocalSecretStore:  # type: ignore[no-untyped-def]
    return LocalSecretStore(tmp_path / "secrets.json", new_key(), writable=True)


def test_a_secret_is_read_once_and_then_kept_for_a_while(store: LocalSecretStore) -> None:
    ref = store.put("openai-uae", SecretStr("made-up-secret-one"))
    clock = Clock()
    cache = SecretCache(store, clock=clock)
    assert cache.get(ref).get_secret_value() == "made-up-secret-one"
    store.disable(ref)  # someone switched it off: running calls may still use it for a few minutes
    clock.now += LONGEST - 1
    assert cache.get(ref).get_secret_value() == "made-up-secret-one"


def test_after_five_minutes_the_store_decides_again(store: LocalSecretStore) -> None:
    ref = store.put("openai-uae", SecretStr("made-up-secret-one"))
    clock = Clock()
    cache = SecretCache(store, clock=clock)
    cache.get(ref)
    store.disable(ref)
    clock.now += LONGEST
    with pytest.raises(SecretDisabled):
        cache.get(ref)
    store.enable(ref)
    assert cache.get(ref).get_secret_value() == "made-up-secret-one"  # nothing stale was kept


def test_never_longer_than_five_minutes() -> None:
    assert LONGEST == 300
    with pytest.raises(ValueError, match="at most 300 seconds"):
        SecretCache(object(), seconds=301)  # type: ignore[arg-type]


def test_the_cache_never_shows_a_secret(store: LocalSecretStore) -> None:
    ref = store.put("openai-uae", SecretStr("made-up-secret-one"))
    cache = SecretCache(store)
    cache.get(ref)
    assert "made-up-secret-one" not in repr(cache) + str(cache) + repr(vars(cache))
