"""Creates the random secrets of a new copy on its first start. Later starts keep them.

Each part gets a folder with only the secrets it needs, so a container never sees the passwords of the others.
Run with: python -m llm_control.init_secrets /secrets
"""

import secrets
import sys
from pathlib import Path

# One database login for each part. They are created by schema.sql without a password; migrate gives each one.
LOGINS = ("app_sign_in", "app_control", "app_worker", "app_reporting", "app_platform", "app_prompt_reader")
CONTROL_LOGINS = ("app_sign_in", "app_control", "app_reporting", "app_platform", "app_prompt_reader")

VALKEY_CONF = """# Written on the first start. Every write is saved to disk at once, so no queued record is lost.
requirepass {password}
appendonly yes
appendfsync always
dir /data
"""


def _new() -> str:
    return secrets.token_urlsafe(36)


def _existing_or_new(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else _new()


def _write(path: Path, value: str) -> None:
    if path.exists():
        return
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    path.chmod(0o444)


def create_secrets(root: Path) -> None:
    owner = _existing_or_new(root / "postgres" / "password")
    valkey = _existing_or_new(root / "gateway" / "valkey_password")
    logins = {login: _existing_or_new(root / "migrate" / login) for login in LOGINS}

    files = {
        "postgres/password": owner,
        "migrate/owner_password": owner,
        "valkey/valkey.conf": VALKEY_CONF.format(password=valkey),
        "gateway/valkey_password": valkey,
        "control/valkey_password": valkey,
        "worker/valkey_password": valkey,
        "worker/app_worker": logins["app_worker"],
        **{f"migrate/{login}": value for login, value in logins.items()},
        **{f"control/{login}": logins[login] for login in CONTROL_LOGINS},
    }
    for name, value in files.items():
        _write(root / name, value)


if __name__ == "__main__":
    create_secrets(Path(sys.argv[1] if len(sys.argv) > 1 else "/secrets"))
    print("Secrets are ready.")
