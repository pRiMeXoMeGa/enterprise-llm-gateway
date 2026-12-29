"""The Gateway frame: settings, health and the rule that it has no database login."""

import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import Services, write_secret
from llm_gateway.app import create_app
from llm_gateway.settings import GatewaySettings
from llm_shared.settings import SettingsError, load


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def test_the_gateway_has_no_database_settings() -> None:
    assert not [name for name in GatewaySettings.model_fields if name.startswith("database")]


def test_the_gateway_refuses_to_start_without_the_valkey_password() -> None:
    with pytest.raises(SettingsError) as caught:
        load(GatewaySettings, {})
    assert caught.value.problems == ["VALKEY_PASSWORD_FILE is not set. It must name a file that holds the secret."]


def test_alive_but_not_ready_while_valkey_cannot_be_reached(tmp_path: Path) -> None:
    settings = load(
        GatewaySettings,
        {
            "VALKEY_HOST": "127.0.0.1",
            "VALKEY_PORT": str(free_port()),
            "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
        },
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["checks"] == {"valkey": "failed"}


@pytest.mark.services
def test_ready_with_valkey(services: Services, tmp_path: Path) -> None:
    settings = load(
        GatewaySettings,
        {
            "VALKEY_HOST": services.valkey_host,
            "VALKEY_PORT": str(services.valkey_port),
            "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", services.valkey_password),
        },
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").json() == {"status": "ready", "checks": {"valkey": "ok"}}
