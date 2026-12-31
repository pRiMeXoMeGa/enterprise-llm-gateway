"""Where provider secrets live. The database only ever holds a reference to them.

Every store has the same actions, so the product moves from the local file to Azure Key Vault (and later AWS
Secrets Manager or HashiCorp Vault) by changing a setting. Names follow Azure Key Vault's rules, the strictest
of them, so a name that works here works everywhere. A version can be switched off, so an old secret stops
working without being lost, and switched on again to go back to it.

The local store is one file. Each secret is encrypted with AES-256-GCM under a master key created on the
first start. The secret's name and version are bound into the encryption, so a value moved to another name,
or a file changed by hand, is refused instead of read.

Azure Key Vault signs in with the managed identity of the machine it runs on. Its token comes from that machine,
so nothing goes to an address outside the region; the vault's own address must be in the region file's
service_hosts, as every service address is.
"""

import asyncio
import base64
import json
import os
import re
import secrets
import threading
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import AnyHttpUrl, BaseModel, SecretStr, field_validator, model_validator

from llm_shared.health import Check
from llm_shared.settings import NeededUnless, OptionalSecretFile

_NAME = re.compile(r"^[0-9A-Za-z-]{1,127}$")
_VERSION = re.compile(r"^[0-9a-f]{32}$")
FORMAT = 1


class SecretNotFound(LookupError):
    def __init__(self, ref: SecretRef) -> None:
        super().__init__(f"No secret with the reference {ref}")


class SecretDisabled(SecretNotFound):
    """The version exists but was switched off: it cannot be read until it is switched on again."""

    def __init__(self, ref: SecretRef) -> None:
        LookupError.__init__(self, f"The secret {ref.name}, version {ref.version}, is switched off.")


class ReadOnlySecretStore(PermissionError):
    """This copy of the store may only read. The Gateway's copy is like this."""


class SecretStoreDamaged(Exception):
    """The file was changed outside the product, or the master key is wrong. Nothing is guessed."""


def check_name(name: str) -> None:
    if not _NAME.match(name):
        raise ValueError("A secret name has 1 to 127 letters, digits and hyphens.")


@dataclass(frozen=True)
class SecretRef:
    """Names one version of one secret. This is what the database stores, as text: name/version."""

    name: str
    version: str

    def __str__(self) -> str:
        return f"{self.name}/{self.version}"

    @classmethod
    def parse(cls, text: str) -> SecretRef:
        name, _, version = text.partition("/")
        check_name(name)
        if not _VERSION.match(version):
            raise ValueError("A secret reference ends with a version of 32 hexadecimal digits.")
        return cls(name, version)


class SecretStore(Protocol):
    def put(self, name: str, value: SecretStr) -> SecretRef:
        """Saves a new version and returns its reference. Earlier versions stay readable."""
        ...

    def get(self, ref: SecretRef) -> SecretStr:
        """Reads one version. Raises SecretNotFound if there is none."""
        ...

    def versions(self, name: str) -> list[SecretRef]:
        """Every version of a secret, newest first, also those switched off."""
        ...

    def disable(self, ref: SecretRef) -> None:
        """Switches one version off, so reading it is refused with SecretDisabled. SecretNotFound if there is none."""
        ...

    def enable(self, ref: SecretRef) -> None:
        """Switches one version on again."""
        ...


def new_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


class LocalSecretStore:
    def __init__(self, path: Path, key: bytes, *, writable: bool) -> None:
        if len(key) != 32:
            raise ValueError("The master key of the secret store must be 32 bytes.")
        self._path, self._cipher, self._writable = path, AESGCM(key), writable
        self._lock = threading.Lock()

    def _read(self) -> dict[str, list[dict[str, Any]]]:
        if not self._path.exists():
            return {}
        data: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise SecretStoreDamaged("The secret store file has an unknown format.")
        entries: dict[str, list[dict[str, Any]]] = data["secrets"]
        return entries

    def _write(self, entries: dict[str, list[dict[str, Any]]]) -> None:
        # Write a new file, then swap it in, so a crash never leaves half a file.
        new = self._path.with_suffix(".new")
        new.write_text(json.dumps({"format": FORMAT, "secrets": entries}, indent=1), encoding="utf-8")
        os.replace(new, self._path)

    def _must_write(self) -> None:
        if not self._writable:
            raise ReadOnlySecretStore("This copy of the secret store can only read.")

    def put(self, name: str, value: SecretStr) -> SecretRef:
        self._must_write()
        check_name(name)
        ref = SecretRef(name, uuid.uuid7().hex)
        nonce = secrets.token_bytes(12)
        data = self._cipher.encrypt(nonce, value.get_secret_value().encode(), str(ref).encode())
        entry = {
            "version": ref.version,
            "created_at": datetime.now(UTC).isoformat(),
            "nonce": base64.b64encode(nonce).decode(),
            "data": base64.b64encode(data).decode(),
        }
        with self._lock:
            entries = self._read()
            entries.setdefault(name, []).insert(0, entry)
            self._write(entries)
        return ref

    def _switch(self, ref: SecretRef, *, on: bool) -> None:
        self._must_write()
        with self._lock:
            entries = self._read()
            for entry in entries.get(ref.name, []):
                if entry["version"] == ref.version:
                    if on:
                        entry.pop("disabled", None)
                    else:
                        entry["disabled"] = True
                    self._write(entries)
                    return
        raise SecretNotFound(ref)

    def disable(self, ref: SecretRef) -> None:
        self._switch(ref, on=False)

    def enable(self, ref: SecretRef) -> None:
        self._switch(ref, on=True)

    def get(self, ref: SecretRef) -> SecretStr:
        for entry in self._read().get(ref.name, []):
            if entry["version"] == ref.version:
                if entry.get("disabled"):
                    raise SecretDisabled(ref)
                try:
                    plain = self._cipher.decrypt(
                        base64.b64decode(entry["nonce"]), base64.b64decode(entry["data"]), str(ref).encode()
                    )
                except InvalidTag:
                    raise SecretStoreDamaged(
                        f"The secret {ref} cannot be read: the file was changed or the key is wrong."
                    ) from None
                return SecretStr(plain.decode())
        raise SecretNotFound(ref)

    def versions(self, name: str) -> list[SecretRef]:
        return [SecretRef(name, e["version"]) for e in self._read().get(name, [])]

    def check(self) -> None:
        """Readiness: the file, if there is one, can be read."""
        self._read()


class KeyVaultClient(Protocol):
    """The calls this store makes on Microsoft's SecretClient. Its replies carry .properties.version and .value,
    and the versions listed carry .version and .created_on."""

    def set_secret(self, name: str, value: str) -> Any: ...
    def get_secret(self, name: str, version: str | None = None) -> Any: ...
    def list_properties_of_secret_versions(self, name: str) -> Iterable[Any]: ...
    def update_secret_properties(self, name: str, version: str | None = None, *, enabled: bool) -> Any: ...


class AzureKeyVaultStore:
    """Azure Key Vault, through Microsoft's own client. Key Vault keeps every version, as the local file does."""

    def __init__(self, client: KeyVaultClient, *, writable: bool = True) -> None:
        self._client, self._writable = client, writable

    def _must_write(self) -> None:
        if not self._writable:
            raise ReadOnlySecretStore("This copy of the secret store can only read.")

    def put(self, name: str, value: SecretStr) -> SecretRef:
        self._must_write()
        check_name(name)
        made = self._client.set_secret(name, value.get_secret_value())
        return SecretRef(name, str(made.properties.version))

    def get(self, ref: SecretRef) -> SecretStr:
        from azure.core.exceptions import HttpResponseError, ResourceNotFoundError

        try:
            found = self._client.get_secret(ref.name, ref.version)
        except ResourceNotFoundError:
            raise SecretNotFound(ref) from None
        except HttpResponseError as e:
            if e.status_code == 403 and "disabled" in str(e.message).lower():
                raise SecretDisabled(ref) from None
            raise
        return SecretStr(found.value or "")

    def versions(self, name: str) -> list[SecretRef]:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            found = list(self._client.list_properties_of_secret_versions(name))
        except ResourceNotFoundError:
            return []
        # Key Vault promises no order, and its version names carry none: the newest is the one created last.
        found.sort(key=lambda p: p.created_on or datetime.min.replace(tzinfo=UTC), reverse=True)
        return [SecretRef(name, str(p.version)) for p in found if p.version]

    def _switch(self, ref: SecretRef, *, on: bool) -> None:
        from azure.core.exceptions import ResourceNotFoundError

        self._must_write()
        try:
            self._client.update_secret_properties(ref.name, ref.version, enabled=on)
        except ResourceNotFoundError:
            raise SecretNotFound(ref) from None

    def disable(self, ref: SecretRef) -> None:
        self._switch(ref, on=False)

    def enable(self, ref: SecretRef) -> None:
        self._switch(ref, on=True)

    def check(self) -> None:
        """Readiness: the vault answers. A secret that does not exist is a fine answer."""
        self.versions("readiness-check")


class SecretStoreSettings(BaseModel, frozen=True):
    """local: an encrypted file in this copy, the safe start that needs no outside account.
    azure_key_vault: Azure Key Vault at AZURE_KEY_VAULT_URL, which must be in the region file's service_hosts.
    AZURE_CLIENT_ID chooses one of several managed identities of the machine; leave it out for the only one."""

    secret_store: Literal["local", "azure_key_vault"] = "local"  # noqa: S105  (the kind of store, not a password)
    secret_store_path: Path = Path("/var/lib/llm-vault/secrets.json")
    secret_store_key: Annotated[OptionalSecretFile, NeededUnless("secret_store", "azure_key_vault")] = None
    azure_key_vault_url: AnyHttpUrl | None = None
    azure_client_id: str | None = None

    @field_validator("azure_key_vault_url", "azure_client_id", mode="before")
    @classmethod
    def empty_means_none(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def what_the_store_needs(self) -> SecretStoreSettings:
        if self.secret_store == "azure_key_vault":  # noqa: S105
            url = self.azure_key_vault_url
            if url is None or url.scheme != "https":
                raise ValueError("AZURE_KEY_VAULT_URL must be the https address of the vault.")
        return self


type Store = LocalSecretStore | AzureKeyVaultStore


def open_store(settings: SecretStoreSettings, *, writable: bool) -> Store:
    if settings.secret_store == "azure_key_vault":  # noqa: S105
        from azure.identity import ManagedIdentityCredential
        from azure.keyvault.secrets import SecretClient

        credential = ManagedIdentityCredential(client_id=settings.azure_client_id)
        client = SecretClient(str(settings.azure_key_vault_url), credential)
        return AzureKeyVaultStore(client, writable=writable)
    assert settings.secret_store_key is not None
    key = base64.urlsafe_b64decode(settings.secret_store_key.get_secret_value())
    return LocalSecretStore(settings.secret_store_path, key, writable=writable)


def readiness_check(store: Store) -> Check:
    async def run() -> None:
        await asyncio.to_thread(store.check)

    return run
