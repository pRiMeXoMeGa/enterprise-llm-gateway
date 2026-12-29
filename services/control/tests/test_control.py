"""Control and the Worker: settings and health."""

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT, Services, write_secret
from llm_control.app import create_app
from llm_control.init_secrets import LOGINS
from llm_control.migrate import migrate
from llm_control.settings import ControlSettings, WorkerSettings
from llm_control.worker.app import create_worker_app
from llm_shared.secret_store import new_key
from llm_shared.settings import SettingsError, load


def store(tmp_path: Path) -> dict[str, str]:
    return {
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
    }


def test_control_names_every_missing_secret() -> None:
    with pytest.raises(SettingsError) as caught:
        load(ControlSettings, {})
    assert [p.split(" ")[0] for p in caught.value.problems] == [
        "SECRET_STORE_KEY_FILE",
        "VALKEY_PASSWORD_FILE",
        "DATABASE_PASSWORD_FILE",
    ]


def test_control_and_worker_use_their_own_logins(tmp_path: Path) -> None:
    env = {
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "v", "x"),
        "DATABASE_PASSWORD_FILE": write_secret(tmp_path, "d", "y"),
        **store(tmp_path),
    }
    assert load(ControlSettings, env).database_user == "app_control"
    assert load(WorkerSettings, env).database_user == "app_worker"


def test_the_public_address_must_be_a_web_address(tmp_path: Path) -> None:
    env = {
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "v", "x"),
        "DATABASE_PASSWORD_FILE": write_secret(tmp_path, "d", "y"),
        "PUBLIC_URL": "localhost",
        **store(tmp_path),
    }
    with pytest.raises(SettingsError) as caught:
        load(ControlSettings, env)
    assert caught.value.problems[0].startswith("PUBLIC_URL must be a web address")


@pytest.mark.services
def test_control_and_worker_are_ready_with_database_and_valkey(
    services: Services, tmp_path: Path, fresh_database: str
) -> None:
    (tmp_path / "logins").mkdir()
    for login in LOGINS:
        write_secret(tmp_path / "logins", login, f"made-up-{login}")
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=fresh_database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=ROOT / "database" / "migrations",
        logins=tmp_path / "logins",
    )
    env = {
        "DATABASE_HOST": services.postgres_host,
        "DATABASE_PORT": str(services.postgres_port),
        "DATABASE_NAME": fresh_database,
        "VALKEY_HOST": services.valkey_host,
        "VALKEY_PORT": str(services.valkey_port),
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", services.valkey_password),
        **store(tmp_path),
    }
    control = load(ControlSettings, {**env, "DATABASE_PASSWORD_FILE": str(tmp_path / "logins" / "app_control")})
    worker = load(WorkerSettings, {**env, "DATABASE_PASSWORD_FILE": str(tmp_path / "logins" / "app_worker")})
    with TestClient(create_app(control)) as client:
        assert client.get("/health/ready").json() == {
            "status": "ready",
            "checks": {"database": "ok", "valkey": "ok", "secret_store": "ok"},
        }
    with TestClient(create_worker_app(worker)) as client:
        assert client.get("/health/ready").json() == {"status": "ready", "checks": {"database": "ok", "valkey": "ok"}}


def test_not_ready_without_the_database(tmp_path: Path) -> None:
    env = {
        "DATABASE_HOST": "127.0.0.1",
        "DATABASE_PORT": "1",
        "VALKEY_HOST": "127.0.0.1",
        "VALKEY_PORT": "1",
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "v", "x"),
        "DATABASE_PASSWORD_FILE": write_secret(tmp_path, "d", "y"),
        **store(tmp_path),
    }
    with TestClient(create_app(load(ControlSettings, env))) as client:
        r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"] == {
        "database": "failed",
        "valkey": "failed",
        "secret_store": "ok",
    }
