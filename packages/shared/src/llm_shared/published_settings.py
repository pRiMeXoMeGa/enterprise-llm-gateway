"""A published settings version: what Control signs and every Gateway copy checks before it uses it.

Control signs with an Ed25519 key that only Control has. A Gateway copy holds only the public half, so a stolen
copy cannot make a version of its own. What is signed names the organization and the version number, so no version
can be sent to another organization or under another number. Amounts travel as text, never as floating point.

The same names are used in Valkey by both sides:

- `settings:release:<organization>`: the newest version of one organization, as text
- `settings:index`: the newest version number of every organization
- `settings:published`: the channel on which Control says that a new version is there
- `gateway:instance:<name>`: which version each organization has in one Gateway copy, and what it refused
"""

import base64
import binascii
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import SecretStr

CHANNEL = "settings:published"
INDEX = "settings:index"
INSTANCES = "gateway:instance:"


def release_key(organization_id: UUID) -> str:
    return f"settings:release:{organization_id}"


def instance_key(name: str) -> str:
    return INSTANCES + name


class BadRelease(Exception):
    """A version that is broken, changed or not signed by a known key. It is never used."""


@dataclass(frozen=True)
class Release:
    organization_id: UUID
    version: int
    snapshot: dict[str, Any]
    checksum: bytes
    signature: bytes
    key_name: str


def _no_floats(value: object) -> None:
    if isinstance(value, dict):
        for v in value.values():
            _no_floats(v)
    elif isinstance(value, list):
        for v in value:
            _no_floats(v)
    elif not (value is None or isinstance(value, str | int | bool)):
        raise TypeError(f"A settings version holds only text, whole numbers and yes or no, not {type(value).__name__}.")


def canonical(organization_id: UUID, version: int, snapshot: dict[str, Any]) -> bytes:
    """The exact bytes that are signed: the same whatever the order of the settings."""
    _no_floats(snapshot)
    body = {"organization_id": str(organization_id), "version": version, "snapshot": snapshot}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def _key_name(public: Ed25519PublicKey) -> str:
    return "ed25519-" + hashlib.sha256(public.public_bytes_raw()).hexdigest()[:16]


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def new_key_pair() -> tuple[SecretStr, str]:
    """A new signing key for Control, and its public half for the Gateway, both as text."""
    private = Ed25519PrivateKey.generate()
    return SecretStr(_b64(private.private_bytes_raw())), _b64(private.public_key().public_bytes_raw())


class Signer:
    def __init__(self, private_key: SecretStr) -> None:
        self._key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key.get_secret_value().strip()))
        self.key_name = _key_name(self._key.public_key())
        self.public_key = _b64(self._key.public_key().public_bytes_raw())  # for the Gateway: not a secret

    def sign(self, organization_id: UUID, version: int, snapshot: dict[str, Any]) -> Release:
        if version < 1:
            raise ValueError("A version number starts at 1.")
        body = canonical(organization_id, version, snapshot)
        return Release(
            organization_id, version, snapshot, hashlib.sha256(body).digest(), self._key.sign(body), self.key_name
        )

    def __repr__(self) -> str:
        return f"Signer({self.key_name})"


def to_text(release: Release) -> str:
    return json.dumps(
        {
            "organization_id": str(release.organization_id),
            "version": release.version,
            "snapshot": release.snapshot,
            "checksum": _b64(release.checksum),
            "signature": _b64(release.signature),
            "key_name": release.key_name,
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )


def from_text(text: str | bytes) -> Release:
    """Reads a version as it was sent. It is not yet checked: see Verifier."""
    try:
        sent = json.loads(text)
        release = Release(
            UUID(sent["organization_id"]),
            sent["version"],
            sent["snapshot"],
            base64.b64decode(sent["checksum"], validate=True),
            base64.b64decode(sent["signature"], validate=True),
            sent["key_name"],
        )
    except (ValueError, TypeError, KeyError, binascii.Error) as e:
        raise BadRelease("The version cannot be read.") from e
    if not isinstance(release.version, int) or isinstance(release.version, bool) or release.version < 1:
        raise BadRelease("The version number is not valid.")
    if not isinstance(release.snapshot, dict) or not isinstance(release.key_name, str):
        raise BadRelease("The version cannot be read.")
    return release


class Verifier:
    """Checks versions against the public keys this Gateway copy trusts. More than one key lets Control change
    its key while copies still accept versions signed with the old one."""

    def __init__(self, public_keys: Sequence[str]) -> None:
        keys = [Ed25519PublicKey.from_public_bytes(base64.b64decode(k.strip())) for k in public_keys if k.strip()]
        if not keys:
            raise ValueError("The Gateway needs at least one public key to check settings versions.")
        self._keys = {_key_name(k): k for k in keys}
        self.key_names = list(self._keys)

    def verify(self, text: str | bytes, organization_id: UUID) -> Release:
        release = from_text(text)
        if release.organization_id != organization_id:
            raise BadRelease("The version belongs to another organization.")
        key = self._keys.get(release.key_name)
        if key is None:
            raise BadRelease("The version was signed with a key this copy does not know.")
        try:
            body = canonical(release.organization_id, release.version, release.snapshot)
        except (TypeError, ValueError) as e:
            raise BadRelease("The version holds a value that is not allowed.") from e
        if hashlib.sha256(body).digest() != release.checksum:
            raise BadRelease("The checksum does not match the settings.")
        try:
            key.verify(release.signature, body)
        except InvalidSignature as e:
            raise BadRelease("The signature does not match the settings.") from e
        return release
