"""Creates the random secrets of a new copy on its first start. Later starts keep them.

Each part gets a folder with only the secrets it needs, so a container never sees the passwords of the others.
Run with: python -m llm_control.init_secrets /secrets
"""

import base64
import hashlib
import os
import secrets
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import SecretStr

from llm_shared.published_settings import Signer, new_key_pair

# One database login for each part. They are created by schema.sql without a password; migrate gives each one.
LOGINS = ("app_sign_in", "app_control", "app_worker", "app_reporting", "app_platform", "app_prompt_reader")
CONTROL_LOGINS = ("app_sign_in", "app_control", "app_reporting", "app_platform", "app_prompt_reader")

VALKEY_CONF = """# Written again at every start, from the parts' passwords. Valkey keeps only their fingerprints.
# Every write is saved to disk at once, so no queued record is lost.
appendonly yes
appendfsync always
dir /data
{users}
"""
# What each part may do in Valkey. Later steps add what they need, and a test tries each rule.
# - gateway: read the published settings, follow their channel and write its own report.
# - worker: read the Gateway copies' reports.
# - control: its own work, but nothing that runs Valkey itself (such as FLUSHALL, CONFIG, ACL or KEYS).
# - health: the health check of the Valkey container, which may only ask whether Valkey answers.
VALKEY_RULES = {
    "gateway": "resetkeys %R~settings:* %RW~gateway:instance:* resetchannels &settings:published"
    " -@all +ping +get +set +hgetall +subscribe +unsubscribe +client|setinfo",
    "worker": "resetkeys %R~gateway:instance:* resetchannels -@all +ping +scan +get +client|setinfo",
    "control": "resetkeys ~* resetchannels &settings:published +@all -@dangerous +client|setinfo",
    "health": "resetkeys resetchannels -@all +ping",
}


def _new() -> str:
    return secrets.token_urlsafe(36)


def _new_key() -> str:
    """The master key of the local secret store: 32 random bytes, as text."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def _existing_or_new(path: Path, new: Callable[[], str] = _new) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else new()


def _write(path: Path, value: str) -> None:
    if path.exists():
        return
    _replace(path, value)


def _replace(path: Path, value: str) -> None:
    """Writes the whole file at once, so a part never reads half of it."""
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    part.write_text(value, encoding="utf-8")
    part.chmod(0o444)
    if path.exists():
        path.chmod(0o644)  # Windows cannot replace a read-only file
    os.replace(part, path)


def _valkey_conf(passwords: dict[str, str]) -> str:
    users = ["user default off resetpass resetkeys resetchannels -@all"]  # no one gets in without a name
    for name, rules in VALKEY_RULES.items():
        fingerprint = hashlib.sha256(passwords[name].encode()).hexdigest()
        users.append(f"user {name} on #{fingerprint} {rules}")
    return VALKEY_CONF.format(users="\n".join(users))


def _valkey_passwords(root: Path) -> dict[str, str]:
    """One password for each part. Copies from before step 1.17 gave all parts the Gateway's: Control and the
    Worker then get new ones, so the Gateway's password opens only the Gateway's user."""
    gateway = _existing_or_new(root / "gateway" / "valkey_password")
    passwords = {"gateway": gateway, "health": _existing_or_new(root / "valkey" / "health_password")}
    for part in ("control", "worker"):
        path = root / part / "valkey_password"
        mine = _existing_or_new(path)
        if mine == gateway:
            mine = _new()
            _replace(path, mine)
        passwords[part] = mine
    return passwords


def create_secrets(root: Path) -> None:
    owner = _existing_or_new(root / "postgres" / "password")
    valkey = _valkey_passwords(root)
    logins = {login: _existing_or_new(root / "migrate" / login) for login in LOGINS}
    vault_key = _existing_or_new(root / "control" / "vault_key", _new_key)
    session_key = _existing_or_new(root / "control" / "session_key")
    # Signs published settings. Only Control has it; the Gateway gets the public half.
    signing_key = _existing_or_new(
        root / "control" / "settings_signing_key", lambda: new_key_pair()[0].get_secret_value()
    )

    files = {
        "postgres/password": owner,
        "migrate/owner_password": owner,
        "valkey/health_password": valkey["health"],
        "gateway/valkey_password": valkey["gateway"],
        "gateway/vault_key": vault_key,
        "control/vault_key": vault_key,
        "control/valkey_password": valkey["control"],
        "control/session_key": session_key,
        "control/settings_signing_key": signing_key,
        "gateway/settings_public_key": Signer(SecretStr(signing_key)).public_key,
        "worker/valkey_password": valkey["worker"],
        "worker/app_worker": logins["app_worker"],
        **{f"migrate/{login}": value for login, value in logins.items()},
        **{f"control/{login}": logins[login] for login in CONTROL_LOGINS},
    }
    for name, value in files.items():
        _write(root / name, value)
    conf = _valkey_conf(valkey)
    if _existing_or_new(root / "valkey" / "valkey.conf", lambda: "") != conf:
        _replace(root / "valkey" / "valkey.conf", conf)


if __name__ == "__main__":
    create_secrets(Path(sys.argv[1] if len(sys.argv) > 1 else "/secrets"))
    print("Secrets are ready.")
