"""Control and the Worker: settings and health."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import Services, control_env, login_env, migrated, write_secret
from llm_control.app import create_app
from llm_control.settings import ControlSettings, WorkerSettings
from llm_control.worker.app import create_worker_app
from llm_shared.settings import SettingsError, load


def test_control_names_every_missing_secret() -> None:
    with pytest.raises(SettingsError) as caught:
        load(ControlSettings, {})
    assert [p.split(" ")[0] for p in caught.value.problems] == [
        "SECRET_STORE_KEY_FILE",
        "VALKEY_PASSWORD_FILE",
        "DATABASE_PASSWORD_FILE",
        "PLATFORM_DATABASE_PASSWORD_FILE",
        "SIGN_IN_DATABASE_PASSWORD_FILE",
        "SESSION_KEY_FILE",
        "SETTINGS_SIGNING_KEY_FILE",
    ]


def test_control_and_worker_use_their_own_logins(tmp_path: Path) -> None:
    env = control_env(tmp_path)
    assert load(ControlSettings, env).database_user == "app_control"
    assert load(WorkerSettings, env).database_user == "app_worker"


def test_a_missing_leaked_password_file_stops_the_start(tmp_path: Path) -> None:
    env = control_env(tmp_path, LEAKED_PASSWORDS_FILE=str(tmp_path / "no-such-list.txt"))
    with pytest.raises(SettingsError) as caught:
        load(ControlSettings, env)
    assert [p.split(" ")[0] for p in caught.value.problems] == ["LEAKED_PASSWORDS_FILE"]


def test_a_leaked_password_file_that_exists_is_accepted(tmp_path: Path) -> None:
    own = tmp_path / "own-list.txt"
    own.write_text("made-up-leaked-password\n", encoding="utf-8")
    assert load(ControlSettings, control_env(tmp_path, LEAKED_PASSWORDS_FILE=str(own))).leaked_passwords_file == own


def test_the_public_address_must_be_a_web_address(tmp_path: Path) -> None:
    with pytest.raises(SettingsError) as caught:
        load(ControlSettings, control_env(tmp_path, PUBLIC_URL="localhost"))
    assert caught.value.problems[0].startswith("PUBLIC_URL must be a web address")


@pytest.mark.services
def test_control_and_worker_are_ready_with_database_and_valkey(
    services: Services, tmp_path: Path, fresh_database: str
) -> None:
    logins = migrated(services, fresh_database, tmp_path / "logins")
    env = control_env(
        tmp_path / "control",
        **login_env(services, fresh_database),
        VALKEY_HOST=services.valkey_host,
        VALKEY_PORT=str(services.valkey_port),
        VALKEY_USER="default",
        VALKEY_PASSWORD_FILE=write_secret(tmp_path, "valkey", services.valkey_password),
    )
    control = load(ControlSettings, {**env, "DATABASE_PASSWORD_FILE": str(logins / "app_control")})
    worker = load(WorkerSettings, {**env, "DATABASE_PASSWORD_FILE": str(logins / "app_worker")})
    with TestClient(create_app(control)) as client:
        assert client.get("/health/ready").json() == {
            "status": "ready",
            "checks": {"database": "ok", "valkey": "ok", "secret_store": "ok"},
        }
    with TestClient(create_worker_app(worker)) as client:
        assert client.get("/health/ready").json() == {"status": "ready", "checks": {"database": "ok", "valkey": "ok"}}


def test_not_ready_without_the_database(tmp_path: Path) -> None:
    env = control_env(tmp_path, DATABASE_HOST="127.0.0.1", DATABASE_PORT="1", VALKEY_HOST="127.0.0.1", VALKEY_PORT="1")
    with TestClient(create_app(load(ControlSettings, env))) as client:
        r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"] == {
        "database": "failed",
        "valkey": "failed",
        "secret_store": "ok",
    }


def test_control_answers_errors_in_the_common_shape(tmp_path: Path) -> None:
    with TestClient(create_app(load(ControlSettings, control_env(tmp_path)))) as client:
        r = client.get("/api/v1/nothing-here")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert r.json()["error"]["request_id"] == r.headers["x-request-id"]
