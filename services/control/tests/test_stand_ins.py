"""Control reports which stand-ins are in use, and production refuses the test model and the local mailbox."""

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import write_secret
from llm_control.app import create_app
from llm_control.settings import ControlSettings
from llm_shared.secret_store import new_key
from llm_shared.settings import SettingsError, load


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    key = tmp_path / "vault_key"
    key.write_text(base64.urlsafe_b64encode(new_key()).decode(), encoding="utf-8")
    return {
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "v", "x"),
        "DATABASE_PASSWORD_FILE": write_secret(tmp_path, "d", "y"),
        "SECRET_STORE_KEY_FILE": str(key),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
        **extra,
    }


def test_the_start_values_use_every_stand_in(tmp_path: Path) -> None:
    s = load(ControlSettings, env(tmp_path, TEST_MODEL_URL="http://test-model:8010"))
    assert s.stand_ins() == ["test_model", "local_mailbox", "local_secret_store"]


def test_an_empty_test_model_address_switches_it_off(tmp_path: Path) -> None:
    assert "test_model" not in load(ControlSettings, env(tmp_path, TEST_MODEL_URL="")).stand_ins()


def test_a_real_mail_service_is_not_a_stand_in(tmp_path: Path) -> None:
    s = load(ControlSettings, env(tmp_path, MAIL_SERVICE="smtp", SMTP_HOST="mail.example.com"))
    assert s.stand_ins() == ["local_secret_store"]


def test_a_real_mail_service_needs_its_address(tmp_path: Path) -> None:
    with pytest.raises(SettingsError) as e:
        load(ControlSettings, env(tmp_path, MAIL_SERVICE="smtp"))
    assert e.value.problems == ["SMTP_HOST is not set. With MAIL_SERVICE=smtp it must name the mail server."]


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        (
            {"TEST_MODEL_URL": "http://test-model:8010", "MAIL_SERVICE": "smtp", "SMTP_HOST": "mail.example.com"},
            "test model",
        ),
        ({}, "local mailbox"),
    ],
)
def test_production_refuses_the_test_model_and_the_local_mailbox(
    tmp_path: Path, extra: dict[str, str], named: str
) -> None:
    with pytest.raises(SettingsError) as e:
        load(ControlSettings, env(tmp_path, ENVIRONMENT="production", **extra))
    assert named in str(e.value) and "ALLOW_TRIAL_PARTS_IN_PRODUCTION=true" in str(e.value)


def test_production_allows_them_only_on_purpose(tmp_path: Path) -> None:
    s = load(
        ControlSettings,
        env(
            tmp_path,
            ENVIRONMENT="production",
            ALLOW_TRIAL_PARTS_IN_PRODUCTION="true",
            TEST_MODEL_URL="http://test-model:8010",
        ),
    )
    assert "test_model" in s.stand_ins()


def test_production_with_real_services_starts(tmp_path: Path) -> None:
    s = load(
        ControlSettings, env(tmp_path, ENVIRONMENT="production", MAIL_SERVICE="smtp", SMTP_HOST="mail.example.com")
    )
    assert s.stand_ins() == ["local_secret_store"]


def test_the_trial_notice_names_the_stand_ins_and_nothing_else(tmp_path: Path) -> None:
    s = load(ControlSettings, env(tmp_path, TEST_MODEL_URL="http://test-model:8010"))
    with TestClient(create_app(s)) as client:
        r = client.get("/api/v1/stand-ins")
    assert r.status_code == 200
    assert r.json() == {"stand_ins": ["test_model", "local_mailbox", "local_secret_store"]}
    assert "test-model" not in r.text and "mailpit" not in r.text
