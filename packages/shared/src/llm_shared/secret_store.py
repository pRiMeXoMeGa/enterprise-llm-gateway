"""Where provider secrets live. The database only ever holds a reference to them.

Every store has the same three actions, so the product can move from the local file to Azure Key Vault,
AWS Secrets Manager or HashiCorp Vault by changing a setting. Names follow Azure Key Vault's rules, the
strictest of them, so a name that works here works everywhere.

The local store is one file. Each secret is encrypted with AES-256-GCM under a master key created on the
first start. The secret's name and version are bound into the encryption, so a value moved to another name,
or a file changed by hand, is refused instead of read.
"""

import asyncio
import base64
import json
import os
import re
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, SecretStr

from llm_shared.health import Check
from llm_shared.settings import SecretFile

_NAME = re.compile(r"^[0-9A-Za-z-]{1,127}$")
_VERSION = re.compile(r"^[0-9a-f]{32}$")
FORMAT = 1


class SecretNotFound(LookupError):
    def __init__(self, ref: SecretRef) -> None:
        super().__init__(f"No secret with the reference {ref}")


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
        """Every version of a secret, newest first."""
        ...


def new_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


class LocalSecretStore:
    def __init__(self, path: Path, key: bytes, *, writable: bool) -> None:
        if len(key) != 32:
            raise ValueError("The master key of the secret store must be 32 bytes.")
        self._path, self._cipher, self._writable = path, AESGCM(key), writable
        self._lock = threading.Lock()

    def _read(self) -> dict[str, list[dict[str, str]]]:
        if not self._path.exists():
            return {}
        data: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise SecretStoreDamaged("The secret store file has an unknown format.")
        entries: dict[str, list[dict[str, str]]] = data["secrets"]
        return entries

    def put(self, name: str, value: SecretStr) -> SecretRef:
        if not self._writable:
            raise ReadOnlySecretStore("This copy of the secret store can only read.")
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
            # Write a new file, then swap it in, so a crash never leaves half a file.
            new = self._path.with_suffix(".new")
            new.write_text(json.dumps({"format": FORMAT, "secrets": entries}, indent=1), encoding="utf-8")
            os.replace(new, self._path)
        return ref

    def get(self, ref: SecretRef) -> SecretStr:
        for entry in self._read().get(ref.name, []):
            if entry["version"] == ref.version:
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


class SecretStoreSettings(BaseModel, frozen=True):
    """local: an encrypted file in this copy. Cloud vaults are added from step 1.14."""

    secret_store: Literal["local"] = "local"  # noqa: S105  (the kind of store, not a password)
    secret_store_path: Path = Path("/var/lib/llm-vault/secrets.json")
    secret_store_key: SecretFile


def open_store(settings: SecretStoreSettings, *, writable: bool) -> LocalSecretStore:
    key = base64.urlsafe_b64decode(settings.secret_store_key.get_secret_value())
    return LocalSecretStore(settings.secret_store_path, key, writable=writable)


def readiness_check(store: LocalSecretStore) -> Check:
    async def run() -> None:
        await asyncio.to_thread(store.check)

    return run
