"""One set of tests for every secret store: the local file now, Azure Key Vault in step 1.14.

FakeCloudStore keeps secrets in memory the way a cloud vault does. If both pass the same tests, code that
uses the interface works with either.
"""

import base64
import json
import logging
import secrets
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import SecretStr

from llm_shared.logs import configure
from llm_shared.secret_store import (
    LocalSecretStore,
    ReadOnlySecretStore,
    SecretNotFound,
    SecretRef,
    SecretStore,
    SecretStoreDamaged,
    check_name,
    new_key,
)

MADE_UP = SecretStr("made-up-provider-secret-" + "0123456789")


class FakeCloudStore:
    """Behaves like a cloud vault: every save is a new version, and old versions stay readable."""

    def __init__(self) -> None:
        self.data: dict[str, list[tuple[str, str]]] = {}

    def put(self, name: str, value: SecretStr) -> SecretRef:
        check_name(name)
        version = uuid.uuid4().hex
        self.data.setdefault(name, []).insert(0, (version, value.get_secret_value()))
        return SecretRef(name, version)

    def get(self, ref: SecretRef) -> SecretStr:
        for version, value in self.data.get(ref.name, []):
            if version == ref.version:
                return SecretStr(value)
        raise SecretNotFound(ref)

    def versions(self, name: str) -> list[SecretRef]:
        return [SecretRef(name, v) for v, _ in self.data.get(name, [])]


def local(tmp_path: Path) -> LocalSecretStore:
    return LocalSecretStore(tmp_path / "secrets.json", new_key(), writable=True)


STORES: dict[str, Callable[[Path], SecretStore]] = {"local file": local, "fake cloud": lambda _: FakeCloudStore()}


@pytest.fixture(params=list(STORES))
def store(request: pytest.FixtureRequest, tmp_path: Path) -> SecretStore:
    return STORES[request.param](tmp_path)


def test_a_saved_secret_can_be_read_with_its_reference(store: SecretStore) -> None:
    ref = store.put("openai-uae", MADE_UP)
    assert store.get(ref).get_secret_value() == MADE_UP.get_secret_value()


def test_a_new_version_leaves_the_old_one_readable(store: SecretStore) -> None:
    old = store.put("openai-uae", SecretStr("made-up-old"))
    new = store.put("openai-uae", SecretStr("made-up-new"))
    assert old != new
    assert store.get(old).get_secret_value() == "made-up-old"
    assert store.get(new).get_secret_value() == "made-up-new"
    assert store.versions("openai-uae") == [new, old]


def test_an_unknown_secret_is_refused(store: SecretStore) -> None:
    with pytest.raises(SecretNotFound):
        store.get(SecretRef("nothing-here", "0" * 32))
    ref = store.put("openai-uae", MADE_UP)
    with pytest.raises(SecretNotFound):
        store.get(SecretRef(ref.name, "f" * 32))
    assert store.versions("nothing-here") == []


@pytest.mark.parametrize("name", ["", "has space", "under_score", "a" * 128, "slash/name", "dot.name"])
def test_names_follow_the_strictest_vault(store: SecretStore, name: str) -> None:
    with pytest.raises(ValueError, match="name"):
        store.put(name, MADE_UP)


def test_a_reference_is_text_that_can_be_stored(store: SecretStore) -> None:
    ref = store.put("openai-uae", MADE_UP)
    assert SecretRef.parse(str(ref)) == ref


def test_a_secret_never_shows_in_text_or_logs(store: SecretStore, capsys: pytest.CaptureFixture[str]) -> None:
    configure("test", "debug")
    value = store.get(store.put("openai-uae", MADE_UP))
    logging.getLogger("x").info("Read %s", value, extra={"value": value})
    assert MADE_UP.get_secret_value() not in repr(value) + str(value) + capsys.readouterr().out
    logging.getLogger().handlers.clear()


# Only the local file ------------------------------------------------------------------------------------------


def test_the_file_holds_no_readable_secret(tmp_path: Path) -> None:
    local(tmp_path).put("openai-uae", MADE_UP)
    assert MADE_UP.get_secret_value() not in (tmp_path / "secrets.json").read_text(encoding="utf-8")


def test_the_gateway_copy_can_read_but_not_write(tmp_path: Path) -> None:
    key = new_key()
    ref = LocalSecretStore(tmp_path / "secrets.json", key, writable=True).put("openai-uae", MADE_UP)
    reader = LocalSecretStore(tmp_path / "secrets.json", key, writable=False)
    assert reader.get(ref).get_secret_value() == MADE_UP.get_secret_value()
    with pytest.raises(ReadOnlySecretStore):
        reader.put("openai-uae", MADE_UP)


def test_a_changed_file_is_noticed(tmp_path: Path) -> None:
    store = local(tmp_path)
    ref = store.put("openai-uae", MADE_UP)
    path = tmp_path / "secrets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    entry = data["secrets"]["openai-uae"][0]
    entry["data"] = base64.b64encode(b"x" * len(base64.b64decode(entry["data"]))).decode()
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SecretStoreDamaged):
        store.get(ref)


def test_a_secret_moved_to_another_name_is_noticed(tmp_path: Path) -> None:
    store = local(tmp_path)
    store.put("openai-uae", MADE_UP)
    path = tmp_path / "secrets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["secrets"]["other-name"] = data["secrets"].pop("openai-uae")
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SecretStoreDamaged):
        store.get(store.versions("other-name")[0])


def test_the_wrong_key_cannot_read(tmp_path: Path) -> None:
    ref = local(tmp_path).put("openai-uae", MADE_UP)
    with pytest.raises(SecretStoreDamaged):
        LocalSecretStore(tmp_path / "secrets.json", new_key(), writable=False).get(ref)


def test_a_key_must_be_long_enough(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        LocalSecretStore(tmp_path / "secrets.json", secrets.token_bytes(16), writable=True)
