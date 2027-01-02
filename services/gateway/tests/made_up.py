"""Made-up companies, keys, models, prices and a made-up provider, for the Gateway's tests of calls.

Nothing here is real: the keys are random, the companies invented, and the provider answers as it is told.
"""

import base64
import hashlib
import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import write_secret
from llm_gateway.app import create_app
from llm_gateway.settings import GatewaySettings
from llm_shared.published_settings import Signer, Verifier, new_key_pair, to_text
from llm_shared.region import REGIONS_DIR
from llm_shared.secret_store import new_key
from llm_shared.settings import load

PRIVATE, PUBLIC = new_key_pair()
SIGNER = Signer(PRIVATE)
ORG, OTHER_ORG, PROJECT, OTHER_PROJECT, TEAM = (uuid.uuid4() for _ in range(5))
CHAT, SMALL, EMBED, RETIRED, TOOLS, REASONS, FOREIGN = (uuid.uuid4() for _ in range(7))
ACCOUNT, OTHER_ACCOUNT = uuid.uuid4(), uuid.uuid4()
PROMPT = "Summarise the made-up contract of Example Trading in three lines."
ROOT = Path(__file__).resolve().parents[3]


def a_key(region: str = "uae") -> str:
    return f"gw_{region}_" + base64.urlsafe_b64encode(uuid.uuid4().bytes * 2).decode().rstrip("=")


KEY, LIMITED_KEY, OTHER_KEY = a_key(), a_key(), a_key()


def model(id: uuid.UUID, name: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(id),
        "name": name,
        "kind": "chat",
        "lifecycle": "available",
        "vector_space": None,
        "provider": "test-model",
        "retires_on": None,
        "created": 1798470000,
        "context_tokens": 32000,
        "max_output_tokens": 4000,
        "input_media": ["text"],
        "supports_tools": False,
        "supports_streaming": True,
        "reasoning_levels": [],
        **fields,
    }


def key_row(key: str, project: uuid.UUID = PROJECT, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "fingerprint": hashlib.sha256(key.encode()).hexdigest(),
        "project_id": str(project),
        "team_id": None,
        "user_id": str(uuid.uuid4()),
        "service_account_id": None,
        "allowed_ips": [],
        "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "model_ids": [],
        **fields,
    }


def price(
    model_id: uuid.UUID, input_usd: str, output_usd: str, kind: str = "public", more: dict[str, str] | None = None
) -> dict[str, Any]:
    lines = [
        {"unit": "input_token", "from_input_tokens": 0, "usd_per_million": input_usd},
        {"unit": "output_token", "from_input_tokens": 0, "usd_per_million": output_usd},
        *({"unit": u, "from_input_tokens": 0, "usd_per_million": v} for u, v in (more or {}).items()),
    ]
    return {
        "id": str(uuid.uuid4()),
        "model_id": str(model_id),
        "service_tier": "standard",
        "basis": "provider_price",
        "valid_during": {"from": (datetime.now(UTC) - timedelta(days=1)).isoformat(), "until": None},
        "kind": kind,
        "lines": lines,
    }


def deployment(model_id: uuid.UUID, name: str, account: uuid.UUID = ACCOUNT, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "account_id": str(account),
        "model_id": str(model_id),
        "provider_model_name": name,
        "service_tier": "standard",
        "accepts_formats": ["chat_completions", "responses"],
        "processing_location": "this-computer",
        "status": "enabled",
        **fields,
    }


def account(host: str, id: uuid.UUID = ACCOUNT, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(id),
        "connection_type": "test_model",
        "sign_in_method": "private_network",
        "is_self_hosted": True,
        "endpoint_host": host,
        "base_path": "/v1",
        "plain_http": True,
        "requests_per_minute": None,
        "tokens_per_minute": None,
        "vault_ref": None,
        **fields,
    }


def snapshot(host: str, **changes: Any) -> dict[str, Any]:
    snap: dict[str, Any] = {
        "organization": {"status": "active", "display_currency": "AED", "time_zone": "Asia/Dubai"},
        "models": [
            model(CHAT, "test-chat"),
            model(SMALL, "test-small", max_output_tokens=50),
            model(EMBED, "test-embed", kind="embedding"),
            model(RETIRED, "old-chat", lifecycle="retired"),
            model(TOOLS, "tool-chat", supports_tools=True, input_media=["text", "image"]),
            model(REASONS, "thinking-chat", reasoning_levels=["low", "medium"]),
        ],
        "accounts": [account(host)],
        "deployments": [
            deployment(CHAT, "test-chat"),
            deployment(SMALL, "test-small"),
            deployment(EMBED, "test-embed", accepts_formats=["embeddings"]),
            deployment(RETIRED, "test-chat"),
            deployment(TOOLS, "test-chat"),
            deployment(REASONS, "test-chat"),
        ],
        "project_models": [
            {"project_id": str(p), "model_id": str(m), "expires_at": None}
            for p in (PROJECT, OTHER_PROJECT)
            for m in (CHAT, SMALL, EMBED, RETIRED, TOOLS, REASONS)
        ],
        "projects": [project(PROJECT, "adjust"), project(OTHER_PROJECT, "reject")],
        "teams": [{"id": str(TEAM), "project_id": str(PROJECT), "name": "Blue"}],
        "prices": [price(CHAT, "1.00", "2.00"), price(SMALL, "0.10", "0.40")],
        "api_keys": [
            key_row(KEY),
            key_row(LIMITED_KEY, model_ids=[str(SMALL)]),
            key_row(OTHER_KEY, OTHER_PROJECT),
        ],
        "workloads": [],
        "budgets": [],
    }
    snap.update(changes)
    return snap


def project(id: uuid.UUID, on_mismatch: str) -> dict[str, Any]:
    return {
        "id": str(id),
        "name": "Made-up project",
        "environment": "production",
        "data_level": "internal",
        "content_logging": "off",
        "content_retention_days": None,
        "on_mismatch": on_mismatch,
        "default_max_output_tokens": 8000,
    }


def other_company(host: str) -> dict[str, Any]:
    """Another customer, with a model name of its own and its own account."""
    key = key_row(a_key())
    return {
        **snapshot(host),
        "models": [model(FOREIGN, "their-private-chat")],
        "accounts": [account(host, OTHER_ACCOUNT)],
        "deployments": [deployment(FOREIGN, "test-chat", OTHER_ACCOUNT)],
        "project_models": [{"project_id": key["project_id"], "model_id": str(FOREIGN), "expires_at": None}],
        "projects": [project(uuid.UUID(key["project_id"]), "adjust")],
        "api_keys": [key],
    }


def settings(
    tmp_path: Path,
    snaps: dict[uuid.UUID, dict[str, Any]],
    region: str = "uae",
    own_file: Callable[[str], str] = lambda text: text,
    **env: str,
) -> GatewaySettings:
    """A Gateway whose disk holds these versions, with a region file that lets it reach 127.0.0.1 as our server.
    `own_file` changes that file as the owner of a copy may, such as adding the exact address of a resource."""
    published_dir = tmp_path / "settings"
    from llm_gateway.published import PublishedSettings

    holding = PublishedSettings(Verifier([PUBLIC]), published_dir, "test")
    for org, snap in snaps.items():
        assert holding.offer(org, to_text(SIGNER.sign(org, 1, snap)))
    region_file = tmp_path / f"{region}.toml"
    region_file.write_text(
        own_file(
            (REGIONS_DIR / f"{region}.toml")
            .read_text(encoding="utf-8")
            .replace('own_server_hosts = ["test-model"]', 'own_server_hosts = ["test-model", "127.0.0.1"]')
        ),
        encoding="utf-8",
    )
    return load(
        GatewaySettings,
        {
            "SECRET_STORE_KEY_FILE": vault_key(tmp_path),
            "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
            "SETTINGS_PUBLIC_KEY_FILE": write_secret(tmp_path, "settings_public_key", PUBLIC),
            "SETTINGS_FOLDER": str(published_dir),
            "VALKEY_HOST": "127.0.0.1",
            "VALKEY_PORT": "1",
            "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
            "REGION": region,
            "REGION_FILE": str(region_file),
            **env,
        },
    )


def vault_key(tmp_path: Path) -> str:
    """The store's key, made once for the test, so secrets saved with it can be read again."""
    path = tmp_path / "vault_key"
    if not path.exists():
        write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode())
    return str(path)


class Provider:
    """A made-up provider: it keeps what the Gateway sent and answers as told."""

    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []
        self.status = 200
        self.answer: dict[str, Any] | None = None
        self.headers: dict[str, str] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        body = json.loads(request.content)
        answer = self.answer or {
            "id": "chatcmpl-made-up",
            "object": "chat.completion",
            "created": 1798470000,
            "model": body["model"],
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "Made-up answer."}, "finish_reason": "stop"}
            ],
            "usage": {
                "prompt_tokens": 1200,
                "completion_tokens": 300,
                "total_tokens": 1500,
                "prompt_tokens_details": {"cached_tokens": 200},
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }
        return httpx.Response(self.status, json=answer, headers=self.headers)

    def body(self, n: int = -1) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.sent[n].content)
        return found


async def inside(host: str, port: int) -> list[str]:
    return ["10.0.0.9"]  # our own server in the private network, as the name "test-model" would lead


@pytest.fixture(name="gateway")
def gateway_fixture(tmp_path: Path) -> Iterator[tuple[TestClient, Provider]]:
    provider = Provider()
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010"), OTHER_ORG: other_company("test-model:8010")}),
        provider_transport=httpx.MockTransport(provider),
        look_up=inside,
    )
    with TestClient(app) as client:
        yield client, provider


def ask(client: TestClient, key: str = KEY, headers: dict[str, str] | None = None, **body: Any) -> Any:
    fields = {"model": "test-chat", "messages": [{"role": "user", "content": PROMPT}], **body}
    return client.post(
        "/v1/chat/completions", json=fields, headers={"Authorization": f"Bearer {key}", **(headers or {})}
    )


def error_of(r: Any) -> tuple[int, str, str | None]:
    e = r.json()["error"]
    return r.status_code, e["code"], e["param"]
