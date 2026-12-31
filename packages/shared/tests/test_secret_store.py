"""One set of tests for every secret store: the local file, and Azure Key Vault.

Key Vault runs here with a stand-in for Microsoft's client, which keeps secrets in memory and answers the way the
real service does, with the same errors. So the real adapter code is tested, without an Azure account. If both stores
pass the same tests, code that uses the interface works with either.
"""

import base64
import json
import logging
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from azure.core.exceptions import HttpResponseError, ResourceNotFoundError
from pydantic import SecretStr

from llm_shared.logs import configure
from llm_shared.secret_store import (
    AzureKeyVaultStore,
    LocalSecretStore,
    ReadOnlySecretStore,
    SecretDisabled,
    SecretNotFound,
    SecretRef,
    SecretStore,
    SecretStoreDamaged,
    new_key,
)

MADE_UP = SecretStr("made-up-provider-secret-" + "0123456789")


class StandInProperties:
    made = 0

    def __init__(self, name: str, version: str) -> None:
        self.name, self.version, self.enabled = name, version, True
        StandInProperties.made += 1  # Key Vault gives each version its creation time; this keeps them apart
        self.created_on = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=StandInProperties.made)


class StandInSecret:
    def __init__(self, properties: StandInProperties, value: str) -> None:
        self.properties, self.value = properties, value


class StandInKeyVaultClient:
    """Answers like Microsoft's SecretClient: every save is a new version, old versions stay readable, a version
    that was switched off is refused with 403, and an unknown one with 404."""

    def __init__(self) -> None:
        self.data: dict[str, list[StandInSecret]] = {}

    def set_secret(self, name: str, value: str) -> StandInSecret:
        made = StandInSecret(StandInProperties(name, uuid.uuid4().hex), value)
        self.data.setdefault(name, []).insert(0, made)
        return made

    def _find(self, name: str, version: str | None) -> StandInSecret:
        for secret in self.data.get(name, []):
            if version in (None, secret.properties.version):
                return secret
        raise ResourceNotFoundError(message="A secret with (name/id) was not found in this key vault.")

    def get_secret(self, name: str, version: str | None = None) -> StandInSecret:
        found = self._find(name, version)
        if not found.properties.enabled:
            error = HttpResponseError(message="Operation get is not allowed on a disabled secret.")
            error.status_code = 403
            raise error
        return found

    def list_properties_of_secret_versions(self, name: str) -> list[StandInProperties]:
        return [s.properties for s in reversed(self.data.get(name, []))]  # Key Vault promises no order

    def update_secret_properties(self, name: str, version: str | None = None, *, enabled: bool) -> StandInProperties:
        found = self._find(name, version)
        found.properties.enabled = enabled
        return found.properties


def key_vault(_: Path) -> AzureKeyVaultStore:
    return AzureKeyVaultStore(StandInKeyVaultClient())


def local(tmp_path: Path) -> LocalSecretStore:
    return LocalSecretStore(tmp_path / "secrets.json", new_key(), writable=True)


STORES: dict[str, Callable[[Path], SecretStore]] = {"local file": local, "azure key vault": key_vault}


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


def test_a_version_switched_off_cannot_be_read_until_switched_on(store: SecretStore) -> None:
    old = store.put("openai-uae", MADE_UP)
    new = store.put("openai-uae", SecretStr("made-up-newer-secret"))
    store.disable(old)
    with pytest.raises(SecretDisabled):
        store.get(old)
    assert store.get(new).get_secret_value() == "made-up-newer-secret"  # the other version is untouched
    assert old in store.versions("openai-uae")  # switched off is not gone: it can come back
    store.enable(old)
    assert store.get(old).get_secret_value() == MADE_UP.get_secret_value()


def test_switching_off_an_unknown_version_is_refused(store: SecretStore) -> None:
    with pytest.raises(SecretNotFound):
        store.disable(SecretRef("openai-uae", uuid.uuid4().hex))


def test_versions_are_listed_newest_first_whatever_the_vault_returns(store: SecretStore) -> None:
    first = store.put("openai-uae", MADE_UP)
    second = store.put("openai-uae", MADE_UP)
    assert store.versions("openai-uae") == [second, first]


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


def test_a_switched_off_version_stays_switched_off_for_the_reading_copy(tmp_path: Path) -> None:
    key = new_key()
    writer = LocalSecretStore(tmp_path / "secrets.json", key, writable=True)
    ref = writer.put("openai-uae", MADE_UP)
    writer.disable(ref)
    reader = LocalSecretStore(tmp_path / "secrets.json", key, writable=False)
    with pytest.raises(SecretDisabled):
        reader.get(ref)
    with pytest.raises(ReadOnlySecretStore):
        reader.enable(ref)


# Choosing the store --------------------------------------------------------------------------------------------


def test_the_local_store_is_the_safe_start_and_needs_its_key() -> None:
    from llm_shared.secret_store import SecretStoreSettings
    from llm_shared.settings import SettingsError, load

    with pytest.raises(SettingsError) as caught:
        load(SecretStoreSettings, {})
    assert caught.value.problems == ["SECRET_STORE_KEY_FILE is not set. It must name a file that holds the secret."]


def test_key_vault_needs_no_local_key_but_its_https_address(tmp_path: Path) -> None:
    from llm_shared.secret_store import SecretStoreSettings
    from llm_shared.settings import SettingsError, load

    vault = {"SECRET_STORE": "azure_key_vault", "AZURE_KEY_VAULT_URL": "https://made-up-vault.vault.azure.net"}
    assert load(SecretStoreSettings, vault).secret_store_key is None
    with pytest.raises(SettingsError) as caught:
        load(SecretStoreSettings, {**vault, "AZURE_KEY_VAULT_URL": "http://made-up-vault.vault.azure.net"})
    assert caught.value.problems == ["AZURE_KEY_VAULT_URL must be the https address of the vault."]


def test_empty_vault_settings_mean_none_so_compose_can_pass_them_on(tmp_path: Path) -> None:
    from llm_shared.secret_store import SecretStoreSettings
    from llm_shared.settings import load

    key = tmp_path / "key"
    key.write_text(base64.urlsafe_b64encode(new_key()).decode(), encoding="utf-8")
    found = load(
        SecretStoreSettings,
        {"SECRET_STORE": "local", "SECRET_STORE_KEY_FILE": str(key), "AZURE_KEY_VAULT_URL": "", "AZURE_CLIENT_ID": ""},
    )
    assert (found.azure_key_vault_url, found.azure_client_id) == (None, None)
