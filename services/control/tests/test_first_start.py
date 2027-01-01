"""The first start creates random secrets by itself, never fixed ones, and later starts keep them."""

import base64
import hashlib
import stat
from pathlib import Path

from pydantic import SecretStr
from pytest import MonkeyPatch

from llm_control import init_secrets
from llm_control.init_secrets import LOGINS, create_secrets
from llm_control.settings import ControlSettings, WorkerSettings
from llm_gateway.settings import GatewaySettings
from llm_shared.published_settings import Signer


def read_all(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)).replace("\\", "/"): p.read_text(encoding="utf-8")
        for p in root.rglob("*")
        if p.is_file()
    }


def test_each_part_gets_only_the_secrets_it_needs(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    files = set(read_all(tmp_path))
    assert {
        "postgres/password",
        "valkey/valkey.conf",
        "valkey/health_password",
        "gateway/valkey_password",
        "control/valkey_password",
        "control/app_control",
        "worker/valkey_password",
        "worker/app_worker",
        "migrate/owner_password",
        "control/vault_key",
        "control/session_key",
        "gateway/vault_key",
    } <= files
    assert {f"migrate/{login}" for login in LOGINS} <= files
    # The Gateway gets the public half of the settings key only, so it cannot sign a version of its own.
    assert {f for f in files if f.startswith("gateway/")} == {
        "gateway/valkey_password",
        "gateway/vault_key",
        "gateway/settings_public_key",
    }
    assert [f for f in files if f.endswith("settings_signing_key")] == ["control/settings_signing_key"]


def test_secrets_are_long_random_and_different(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    values = [
        v
        for k, v in read_all(tmp_path).items()
        if k
        in {
            "postgres/password",
            "gateway/valkey_password",
            "control/valkey_password",
            "worker/valkey_password",
            "valkey/health_password",
            "control/session_key",
        }
        or k.startswith("migrate/app_")
    ]
    assert all(len(v) >= 40 for v in values)
    assert len(set(values)) == len(values)
    other = tmp_path / "other"
    create_secrets(other)
    assert read_all(other)["postgres/password"] != read_all(tmp_path)["postgres/password"]


def test_copies_of_one_secret_match(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    s = read_all(tmp_path)
    assert s["postgres/password"] == s["migrate/owner_password"]
    assert s["control/app_control"] == s["migrate/app_control"] and s["worker/app_worker"] == s["migrate/app_worker"]
    assert s["control/vault_key"] == s["gateway/vault_key"]


def test_the_secret_store_key_is_32_random_bytes(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    assert len(base64.urlsafe_b64decode((tmp_path / "control" / "vault_key").read_text(encoding="utf-8"))) == 32


def test_a_copy_from_an_earlier_version_gets_the_new_secrets(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    before = read_all(tmp_path)
    for name in ("control/vault_key", "gateway/vault_key"):
        (tmp_path / name).chmod(0o644)
        (tmp_path / name).unlink()
    create_secrets(tmp_path)
    after = read_all(tmp_path)
    assert after["control/vault_key"] == after["gateway/vault_key"]
    assert {k: v for k, v in after.items() if "vault_key" not in k} == {
        k: v for k, v in before.items() if "vault_key" not in k
    }


def test_the_gateway_gets_the_public_half_of_controls_signing_key(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    s = read_all(tmp_path)
    assert Signer(SecretStr(s["control/settings_signing_key"])).public_key == s["gateway/settings_public_key"]
    other = tmp_path / "other"
    create_secrets(other)
    assert read_all(other)["control/settings_signing_key"] != s["control/settings_signing_key"]


def test_a_copy_from_before_gets_a_signing_key_and_a_lost_public_half_comes_back(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    for name in ("control/settings_signing_key", "gateway/settings_public_key"):
        (tmp_path / name).chmod(0o644)
        (tmp_path / name).unlink()
    create_secrets(tmp_path)
    s = read_all(tmp_path)
    assert Signer(SecretStr(s["control/settings_signing_key"])).public_key == s["gateway/settings_public_key"]
    kept = s["control/settings_signing_key"]
    (tmp_path / "gateway/settings_public_key").chmod(0o644)
    (tmp_path / "gateway/settings_public_key").unlink()
    create_secrets(tmp_path)
    again = read_all(tmp_path)
    assert again["control/settings_signing_key"] == kept  # the key is never changed by a start
    assert Signer(SecretStr(kept)).public_key == again["gateway/settings_public_key"]


def test_each_part_has_its_own_valkey_user_and_valkey_keeps_no_password(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    s = read_all(tmp_path)
    conf = s["valkey/valkey.conf"]
    assert "requirepass" not in conf
    assert "user default off" in conf  # no one gets in without a name
    for part in ("gateway", "control", "worker"):
        password = s[f"{part}/valkey_password"]
        assert password not in conf
        assert f"user {part} on #{hashlib.sha256(password.encode()).hexdigest()} " in conf
    assert f"user health on #{hashlib.sha256(s['valkey/health_password'].encode()).hexdigest()} " in conf
    # Each part's settings name its user by default.
    assert (
        GatewaySettings.model_fields["valkey_user"].default,
        ControlSettings.model_fields["valkey_user"].default,
    ) == (
        "gateway",
        "control",
    )
    assert WorkerSettings.model_fields["valkey_user"].default == "worker"


def test_a_copy_with_one_shared_valkey_password_gets_one_for_each_part(tmp_path: Path) -> None:
    """Copies from before step 1.17 gave all parts the Gateway's Valkey password, and wrote it in valkey.conf."""
    create_secrets(tmp_path)
    shared = (tmp_path / "gateway" / "valkey_password").read_text(encoding="utf-8")
    for name, value in {
        "control/valkey_password": shared,
        "worker/valkey_password": shared,
        "valkey/valkey.conf": f"requirepass {shared}\nappendonly yes\n",
    }.items():
        (tmp_path / name).chmod(0o644)
        (tmp_path / name).write_text(value, encoding="utf-8")
    (tmp_path / "valkey" / "health_password").chmod(0o644)
    (tmp_path / "valkey" / "health_password").unlink()
    create_secrets(tmp_path)
    s = read_all(tmp_path)
    assert s["gateway/valkey_password"] == shared  # the Gateway keeps its own
    assert len({s["gateway/valkey_password"], s["control/valkey_password"], s["worker/valkey_password"]}) == 3
    assert shared not in s["valkey/valkey.conf"] and "requirepass" not in s["valkey/valkey.conf"]
    assert "appendonly yes" in s["valkey/valkey.conf"]
    assert not (tmp_path / "control" / "valkey_password").stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def test_changed_valkey_rules_are_written_at_the_next_start(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """A later step that needs one more command changes the rules; the files stay read-only throughout."""
    create_secrets(tmp_path)
    monkeypatch.setitem(init_secrets.VALKEY_RULES, "worker", init_secrets.VALKEY_RULES["worker"] + " +xadd")
    create_secrets(tmp_path)
    conf = (tmp_path / "valkey" / "valkey.conf").read_text(encoding="utf-8")
    assert "+xadd" in conf
    assert not (tmp_path / "valkey" / "valkey.conf").stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def test_a_second_start_keeps_the_secrets(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    before = read_all(tmp_path)
    create_secrets(tmp_path)
    assert read_all(tmp_path) == before


def test_secret_files_cannot_be_changed_by_the_services(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    mode = (tmp_path / "postgres" / "password").stat().st_mode
    assert not mode & (stat.S_IWGRP | stat.S_IWOTH)


def test_a_copy_from_before_gets_its_new_secrets_and_keeps_the_old(tmp_path: Path) -> None:
    create_secrets(tmp_path)
    before = read_all(tmp_path)
    (tmp_path / "control" / "session_key").chmod(0o644)
    (tmp_path / "control" / "session_key").unlink()
    create_secrets(tmp_path)
    after = read_all(tmp_path)
    assert after.keys() == before.keys()
    assert {k: v for k, v in after.items() if k != "control/session_key"} == {
        k: v for k, v in before.items() if k != "control/session_key"
    }
