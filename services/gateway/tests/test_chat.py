"""Step 1.19: the first answers. POST /v1/chat/completions in OpenAI's format, through the nine steps, normal and
streamed, within the time limits.

A made-up provider (httpx's mock transport) shows exactly what the Gateway sends and how it reads each answer; one
that streams also pauses as told, and notes when the Gateway hangs up on it. The built-in test model, running for
real, shows that the official OpenAI library gets a real answer and its cost.
"""

import asyncio
import base64
import hashlib
import json
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import TestModelServer, _free_port, write_secret
from llm_gateway.app import create_app
from llm_gateway.call import Call
from llm_gateway.call.reply import STREAM_GRACE
from llm_gateway.chat_request import ChatRequest
from llm_gateway.limits import TimeLimits
from llm_gateway.settings import GatewaySettings
from llm_shared.published_settings import Signer, Verifier, new_key_pair, to_text
from llm_shared.region import REGIONS_DIR
from llm_shared.secret_store import new_key, open_store
from llm_shared.settings import load

PRIVATE, PUBLIC = new_key_pair()
SIGNER = Signer(PRIVATE)
ORG, OTHER_ORG, PROJECT, OTHER_PROJECT, TEAM = (uuid.uuid4() for _ in range(5))
CHAT, SMALL, EMBED, RETIRED, TOOLS, REASONS, FOREIGN = (uuid.uuid4() for _ in range(7))
ACCOUNT, OTHER_ACCOUNT = uuid.uuid4(), uuid.uuid4()
PROMPT = "Summarise the made-up contract of Example Trading in three lines."
ROOT = Path(__file__).resolve().parents[3]


def a_key() -> str:
    return "gw_uae_" + base64.urlsafe_b64encode(uuid.uuid4().bytes * 2).decode().rstrip("=")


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


def settings(tmp_path: Path, snaps: dict[uuid.UUID, dict[str, Any]], **env: str) -> GatewaySettings:
    """A Gateway whose disk holds these versions, with a region file that lets it reach 127.0.0.1 as our server."""
    published_dir = tmp_path / "settings"
    from llm_gateway.published import PublishedSettings

    holding = PublishedSettings(Verifier([PUBLIC]), published_dir, "test")
    for org, snap in snaps.items():
        assert holding.offer(org, to_text(SIGNER.sign(org, 1, snap)))
    region = tmp_path / "uae.toml"
    region.write_text(
        (REGIONS_DIR / "uae.toml")
        .read_text(encoding="utf-8")
        .replace('own_server_hosts = ["test-model"]', 'own_server_hosts = ["test-model", "127.0.0.1"]'),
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
            "REGION_FILE": str(region),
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


@pytest.fixture
def gateway(tmp_path: Path) -> Iterator[tuple[TestClient, Provider]]:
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


# The answer ------------------------------------------------------------------------------------------------------


def test_an_answer_comes_back_with_its_gateway_part_and_exact_cost(gateway: tuple[TestClient, Provider]) -> None:
    client, _ = gateway
    r = ask(client, headers={"Gateway-Run-Id": "nightly-report-7"})
    assert r.status_code == 200, r.text
    reply = r.json()
    assert reply["object"] == "chat.completion" and reply["model"] == "test-chat"
    assert reply["choices"][0]["message"]["content"] == "Made-up answer."
    assert reply["usage"]["prompt_tokens"] == 1200 and reply["usage"]["completion_tokens"] == 300
    g = reply["gateway"]
    assert g["request_id"] == r.headers["x-request-id"] and g["run_id"] == "nightly-report-7"
    assert (g["model"], g["provider"], g["region"], g["attempts"], g["used_fallback"]) == (
        "test-chat",
        "test-model",
        "uae",
        1,
        False,
    )
    # 1,000 new input tokens at $1, 200 cached with no price of their own, 300 output at $2, per million.
    # The cached ones have no price line, so the total is unknown: never $0, never a guess.
    assert g["cost"] == {"total_usd": None, "is_complete": False}
    assert r.headers["gateway-model"] == "test-chat"


def test_the_cost_is_exact_decimal_text_from_the_price_in_force(tmp_path: Path) -> None:
    provider = Provider()
    snap = snapshot("test-model:8010", prices=[price(CHAT, "1.25", "10.00", more={"cached_input_token": "0.125"})])
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        r = ask(client)
    # 1,000 x 1.25 + 200 x 0.125 + 300 x 10.00, per million: 0.00125 + 0.000025 + 0.003
    assert r.json()["gateway"]["cost"] == {"total_usd": "0.0042750000", "is_complete": True}
    assert Decimal(r.json()["gateway"]["cost"]["total_usd"]) == Decimal("0.004275")


def test_a_contract_price_wins_over_the_public_price(tmp_path: Path) -> None:
    provider = Provider()
    prices = [
        price(CHAT, "9.00", "9.00", more={"cached_input_token": "9.00"}),
        price(CHAT, "1.00", "1.00", "contract", more={"cached_input_token": "1.00"}),
    ]
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010", prices=prices)}),
        provider_transport=httpx.MockTransport(provider),
        look_up=inside,
    )
    with TestClient(app) as client:
        assert ask(client).json()["gateway"]["cost"]["total_usd"] == "0.0015000000"  # 1,500 tokens at $1


def test_the_provider_gets_store_off_the_model_name_of_the_account_and_nothing_of_ours(
    gateway: tuple[TestClient, Provider],
) -> None:
    client, provider = gateway
    r = ask(
        client,
        model="tool-chat",
        metadata={"ticket": "made-up-1"},
        user="made-up-person",
        gateway={"tags": {"platform": "help-desk"}, "run_id": "r-1"},
        max_completion_tokens=100,
    )
    assert r.status_code == 200, r.text
    sent = provider.body()
    assert sent["store"] is False and sent["model"] == "test-chat"  # the account's own name for it
    assert "gateway" not in sent and "metadata" not in sent and "user" not in sent
    assert sent["messages"] == [{"role": "user", "content": PROMPT}] and sent["max_completion_tokens"] == 100
    assert {(w["code"], w["field"]) for w in r.json()["gateway"]["warnings"]} == {
        ("value_removed", "metadata"),
        ("value_removed", "user"),
    }
    assert r.json()["gateway"]["run_id"] == "r-1"
    request = provider.sent[-1]
    assert (
        request.url.host == "10.0.0.9" and request.url.scheme == "http" and request.headers["host"] == "test-model:8010"
    )
    assert "authorization" not in request.headers  # our own server in the private network, without a key


def test_a_key_of_the_account_is_read_from_the_store_and_sent_only_over_https(tmp_path: Path) -> None:
    provider = Provider()
    s = settings(tmp_path, {})
    ref = open_store(s, writable=True).put("provider-account-made-up", SecretStr("sk-made-up-secret-1234"))
    openai_account = account(
        "ae.api.openai.com",
        connection_type="openai",
        sign_in_method="api_key",
        is_self_hosted=False,
        plain_http=False,
        vault_ref=str(ref),
    )
    snap = snapshot(
        "x",
        accounts=[openai_account],
        deployments=[deployment(CHAT, "gpt-made-up", processing_location="openai-uae")],
    )

    async def public(host: str, port: int) -> list[str]:
        return ["20.74.0.9"] if host == "ae.api.openai.com" else []  # a public address; nothing connects to it

    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=public)
    with TestClient(app) as client:
        r = ask(client)
    assert r.status_code == 200, r.text
    sent = provider.sent[-1]
    assert sent.url.scheme == "https" and sent.headers["authorization"] == "Bearer sk-made-up-secret-1234"
    assert sent.extensions["sni_hostname"] == "ae.api.openai.com" and sent.url.path == "/v1/chat/completions"
    assert "sk-made-up" not in r.text


# Refused before any provider is asked --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "code", "param"),
    [
        ({"colour": "blue"}, "unsupported_field", "colour"),
        ({"store": True}, "unsupported_field", "store"),
        ({"tools": [{"type": "web_search"}]}, "unsupported_field", "tools.0.type"),
        ({"gateway": {"favourite": 1}}, "unsupported_field", "gateway.favourite"),
        ({"temperature": 3}, "invalid_request", "temperature"),
        ({"messages": []}, "invalid_request", "messages"),
        ({"messages": [{"role": "robot", "content": "x"}]}, "invalid_request", "messages.0.role"),
        ({"model": 7}, "invalid_request", "model"),
    ],
)
def test_a_field_that_is_unknown_or_wrong_is_refused_by_name(
    gateway: tuple[TestClient, Provider], body: dict[str, Any], code: str, param: str
) -> None:
    client, provider = gateway
    assert error_of(ask(client, **body)) == (400, code, param)
    assert provider.sent == []


def test_a_body_that_is_not_json_or_too_large_is_refused(tmp_path: Path) -> None:
    provider = Provider()
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}, MAX_BODY_BYTES="2000"),
        provider_transport=httpx.MockTransport(provider),
        look_up=inside,
    )
    with TestClient(app) as client:
        auth = {"Authorization": f"Bearer {KEY}"}
        broken = client.post("/v1/chat/completions", content=b"{not json", headers=auth)
        assert error_of(broken) == (400, "invalid_request", None)
        assert error_of(ask(client, messages=[{"role": "user", "content": "x" * 3000}])) == (
            413,
            "request_too_large",
            None,
        )
        nobody = client.post("/v1/chat/completions", content=b"x" * 3000, headers={"Authorization": "Bearer no"})
        assert error_of(nobody)[:2] == (401, "invalid_key")  # who calls is known before anything else is read
    assert provider.sent == []


def test_which_models_a_caller_may_ask_for(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    assert error_of(ask(client, model="no-such-model")) == (404, "model_not_found", "model")
    assert error_of(ask(client, model="old-chat")) == (404, "model_retired", "model")
    assert error_of(ask(client, model="test-embed")) == (400, "invalid_request", "model")
    # A key limited to test-small may use only test-small.
    assert error_of(ask(client, LIMITED_KEY, model="test-chat")) == (403, "model_not_allowed", "model")
    assert ask(client, LIMITED_KEY, model="test-small").status_code == 200
    assert len(provider.sent) == 1


def test_a_customer_never_reaches_a_model_of_another_customer(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    # The other customer's model name is unknown here, exactly as a name that does not exist.
    assert error_of(ask(client, model="their-private-chat")) == (404, "model_not_found", "model")
    assert provider.sent == []


def test_a_model_of_the_project_that_is_not_allowed_is_refused(tmp_path: Path) -> None:
    provider = Provider()
    snap = snapshot("test-model:8010")
    snap["project_models"] = [m for m in snap["project_models"] if m["model_id"] != str(CHAT)]
    expired = {"project_id": str(PROJECT), "model_id": str(CHAT), "expires_at": "2026-01-01T00:00:00+00:00"}
    snap["project_models"].append(expired)
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        assert error_of(ask(client)) == (403, "model_not_allowed", "model")
    assert provider.sent == []


@pytest.mark.parametrize(
    "change",
    [
        {"processing_location": "somewhere-else"},  # a place the region does not approve
        {"status": "disabled"},
        {"accepts_formats": ["responses"]},
    ],
)
def test_no_call_goes_to_a_connected_model_that_may_not_answer_here(tmp_path: Path, change: dict[str, Any]) -> None:
    provider = Provider()
    snap = snapshot("test-model:8010", deployments=[deployment(CHAT, "test-chat", **change)])
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        assert error_of(ask(client))[:2] == (503, "no_healthy_route")
    assert provider.sent == []


@pytest.mark.parametrize(
    ("host", "found"),
    [
        ("api.openai.com", ["203.0.113.7"]),  # OpenAI, but not its UAE address
        ("ae.api.openai.com", ["10.0.0.9"]),  # a listed name that leads into a private network
        ("ae.api.openai.com", ["169.254.169.254"]),  # or to the cloud machine's own key service
    ],
)
def test_nothing_leaves_the_region(tmp_path: Path, host: str, found: list[str]) -> None:
    provider = Provider()
    outside = account(host, connection_type="openai", is_self_hosted=False, plain_http=False)
    snap = snapshot("x", accounts=[outside], deployments=[deployment(CHAT, "gpt", processing_location="openai-uae")])

    async def look_up(name: str, port: int) -> list[str]:
        return found

    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=look_up)
    with TestClient(app) as client:
        assert error_of(ask(client))[:2] == (503, "no_healthy_route")
    assert provider.sent == []


# Checks before sending: the project adjusts or refuses, and every change is a warning ---------------------------


def test_an_output_limit_above_the_models_is_reduced_or_refused_as_the_project_says(
    gateway: tuple[TestClient, Provider],
) -> None:
    client, provider = gateway
    r = ask(client, model="test-small", max_completion_tokens=900)  # test-small writes at most 50
    assert r.status_code == 200, r.text
    assert provider.body()["max_completion_tokens"] == 50
    assert r.json()["gateway"]["warnings"] == [
        {"code": "value_reduced", "field": "max_completion_tokens", "asked_for": "900", "used": "50"}
    ]
    refused = ask(client, OTHER_KEY, model="test-small", max_tokens=900)  # a project that refuses changes
    assert error_of(refused) == (400, "model_mismatch", "max_tokens")
    # The caller may choose for one call.
    mine = ask(client, model="test-small", max_completion_tokens=900, gateway={"on_mismatch": "reject"})
    assert error_of(mine) == (400, "model_mismatch", "max_completion_tokens")
    assert len(provider.sent) == 1


def test_without_an_output_limit_the_projects_own_is_used_and_said(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    r = ask(client)
    assert provider.body()["max_completion_tokens"] == 4000  # the project's 8,000, within the model's 4,000
    assert r.json()["gateway"]["warnings"] == [
        {"code": "value_replaced", "field": "max_completion_tokens", "asked_for": None, "used": "4000"}
    ]


def test_tools_and_images_the_model_cannot_take_are_always_refused(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    tool = {"type": "function", "function": {"name": "find_order", "parameters": {"type": "object"}}}
    image = [{"type": "text", "text": "What is this?"}, {"type": "image_url", "image_url": {"url": "data:,"}}]
    # Removing them would change what was asked, so even a project that adjusts refuses.
    assert error_of(ask(client, tools=[tool])) == (400, "model_mismatch", "tools")
    assert error_of(ask(client, messages=[{"role": "user", "content": image}])) == (400, "model_mismatch", "messages")
    assert (
        ask(client, model="tool-chat", tools=[tool], messages=[{"role": "user", "content": image}]).status_code == 200
    )
    assert len(provider.sent) == 1


def test_a_reasoning_level_is_lowered_or_removed_never_raised(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    high = ask(client, model="thinking-chat", reasoning_effort="high")  # it knows low and medium
    assert provider.body()["reasoning_effort"] == "medium"
    assert high.json()["gateway"]["warnings"][0] == {
        "code": "value_replaced",
        "field": "reasoning_effort",
        "asked_for": "high",
        "used": "medium",
    }
    minimal = ask(client, model="thinking-chat", reasoning_effort="minimal")  # nothing lower to choose
    assert error_of(minimal) == (400, "model_mismatch", "reasoning_effort")
    plain = ask(client, reasoning_effort="low")  # a model without reasoning levels
    assert "reasoning_effort" not in provider.body()
    assert plain.json()["gateway"]["warnings"][0]["code"] == "value_removed"
    assert error_of(ask(client, OTHER_KEY, model="thinking-chat", reasoning_effort="high")) == (
        400,
        "model_mismatch",
        "reasoning_effort",
    )


def test_an_input_clearly_longer_than_the_model_takes_is_refused(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    long = "word " * 40_000  # 200,000 characters: far more than 32,000 tokens
    assert error_of(ask(client, messages=[{"role": "user", "content": long}])) == (400, "context_too_long", "messages")
    assert provider.sent == []


# The provider's answer: its errors become ours, and its words are never passed on ------------------------------


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [
        (429, {"retry-after": "7"}, (429, "provider_busy", "7")),
        (500, {}, (502, "provider_error", None)),
        (503, {}, (502, "provider_error", None)),
        (401, {}, (502, "provider_error", None)),
        (404, {}, (404, "model_retired", None)),
        (400, {}, (400, "invalid_request", None)),
    ],
)
def test_a_providers_error_becomes_one_of_ours_without_its_words(
    gateway: tuple[TestClient, Provider], status: int, headers: dict[str, str], expected: tuple[Any, ...]
) -> None:
    client, provider = gateway
    provider.status, provider.headers = status, headers
    provider.answer = {"error": {"message": f"Your prompt was: {PROMPT}", "code": "made_up"}}
    r = ask(client)
    assert (r.status_code, r.json()["error"]["code"], r.headers.get("retry-after")) == expected
    assert PROMPT not in r.text and "made_up" not in r.text


def test_an_answer_the_gateway_cannot_read_is_a_provider_error(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    provider.answer = {"choices": "not a list"}
    assert error_of(ask(client))[:2] == (502, "provider_error")


def test_a_provider_that_cannot_be_reached_is_a_provider_error(tmp_path: Path) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("made-up: nobody is there")

    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(down),
        look_up=inside,
    )
    with TestClient(app) as client:
        assert error_of(ask(client))[:2] == (502, "provider_error")


def test_no_prompt_answer_or_secret_reaches_the_log(
    gateway: tuple[TestClient, Provider], caplog: pytest.LogCaptureFixture
) -> None:
    client, provider = gateway
    with caplog.at_level(logging.DEBUG):
        ask(client)
        provider.status, provider.answer = 500, {"error": {"message": PROMPT}}
        ask(client)
    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert PROMPT not in logged and "Made-up answer" not in logged and KEY not in logged


# The API file and the official library ------------------------------------------------------------------------


def test_the_request_fields_are_those_of_the_api_file() -> None:
    api = yaml.safe_load((ROOT / "api" / "gateway.openapi.yaml").read_text(encoding="utf-8"))
    listed = api["components"]["schemas"]["ChatRequest"]["properties"]
    assert set(ChatRequest.model_fields) == set(listed)
    options = api["components"]["schemas"]["GatewayOptions"]["properties"]
    from llm_gateway.chat_request import GatewayOptions, Tags

    assert set(GatewayOptions.model_fields) == set(options)
    assert set(Tags.model_fields) == set(api["components"]["schemas"]["Tags"]["properties"])


@pytest.fixture
def real(tmp_path: Path, test_model: TestModelServer) -> Iterator[Callable[..., openai.OpenAI]]:
    """A real Gateway in front of the real test model, as the product runs them."""
    port = _free_port()
    s = settings(tmp_path, {ORG: snapshot(f"127.0.0.1:{test_model.port}")})
    server = uvicorn.Server(uvicorn.Config(create_app(s), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    started = time.monotonic()
    while not server.started:
        assert time.monotonic() - started < 10
        time.sleep(0.05)

    def client(key: str = KEY) -> openai.OpenAI:
        return openai.OpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key=key, max_retries=0)

    yield client
    server.should_exit = True
    thread.join(10)


def test_the_official_openai_library_gets_an_answer_and_its_exact_cost(real: Callable[..., openai.OpenAI]) -> None:
    raw = real().chat.completions.with_raw_response.create(
        model="test-small", messages=[{"role": "user", "content": "Hello, test model."}], max_completion_tokens=40
    )
    reply = raw.parse()
    assert reply.choices[0].message.content and reply.choices[0].finish_reason in ("stop", "length")
    assert reply.usage is not None and reply.usage.prompt_tokens > 0 and reply.usage.completion_tokens > 0
    gateway = json.loads(raw.text)["gateway"]
    expected = (
        Decimal(reply.usage.prompt_tokens) * Decimal("0.10") + Decimal(reply.usage.completion_tokens) * Decimal("0.40")
    ) / Decimal(1_000_000)
    assert Decimal(gateway["cost"]["total_usd"]) == expected and gateway["cost"]["is_complete"] is True
    assert gateway["attempts"] == 1 and raw.headers["gateway-model"] == "test-small"


def test_the_official_library_reads_our_errors(real: Callable[..., openai.OpenAI]) -> None:
    with pytest.raises(openai.NotFoundError) as missing:
        real().chat.completions.create(model="no-such-model", messages=[{"role": "user", "content": "Hi"}])
    assert missing.value.code == "model_not_found"
    with pytest.raises(openai.AuthenticationError):
        real("gw_uae_made-up").chat.completions.create(model="test-chat", messages=[{"role": "user", "content": "x"}])


def test_a_secret_the_store_cannot_give_stops_the_call_without_a_crash(tmp_path: Path) -> None:
    provider = Provider()
    missing = account("test-model:8010", vault_ref=f"provider-account-made-up/{uuid.uuid4().hex}")
    snap = snapshot("x", accounts=[missing])
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        assert error_of(ask(client))[:2] == (503, "no_healthy_route")
    (tmp_path / "secrets.json").write_text("damaged", encoding="utf-8")
    with TestClient(app) as client:
        assert error_of(ask(client))[:2] == (503, "no_healthy_route")
    assert provider.sent == []


# Found by the review -------------------------------------------------------------------------------------------


def test_a_model_name_two_providers_share_is_called_as_it_is_listed(tmp_path: Path) -> None:
    provider = Provider()
    hidden, shown = uuid.uuid4(), uuid.uuid4()
    snap = snapshot("test-model:8010")
    # Both are named shared-chat; the one with the lower ID is not allowed, the other is and is connected.
    low, high = sorted([hidden, shown], key=str)
    snap["models"] += [model(low, "shared-chat", provider="openai"), model(high, "shared-chat")]
    snap["deployments"].append(deployment(high, "test-chat"))
    snap["project_models"].append({"project_id": str(PROJECT), "model_id": str(high), "expires_at": None})
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        listed = client.get("/v1/models", headers={"Authorization": f"Bearer {KEY}"}).json()["data"]
        assert "shared-chat" in [m["id"] for m in listed]
        r = ask(client, model="shared-chat")
        assert r.status_code == 200, r.text
        assert r.json()["gateway"]["provider"] == "test-model"


def test_the_length_estimate_counts_text_as_written_and_leaves_pictures_out(
    gateway: tuple[TestClient, Provider],
) -> None:
    client, _ = gateway
    arabic = "مرحبا بكم في " * 2000  # about 26,000 letters: far within 32,000 tokens
    assert ask(client, messages=[{"role": "user", "content": arabic}]).status_code == 200
    chinese = "你好" * 11_000  # 66 KB as written: about 16,500 tokens by the estimate
    assert ask(client, messages=[{"role": "user", "content": chinese}]).status_code == 200
    picture = "data:image/png;base64," + "A" * 150_000
    parts = [{"type": "text", "text": "What is this?"}, {"type": "image_url", "image_url": {"url": picture}}]
    assert ask(client, model="tool-chat", messages=[{"role": "user", "content": parts}]).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi"}],"response_format":{"x":Infinity}}',
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi","extra":NaN}]}',
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi \\ud800"}]}',
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi"}],"response_format":'
        + b"[" * 200_000
        + b"]" * 200_000
        + b"}",
    ],
)
def test_odd_json_from_the_caller_is_refused_not_a_crash(gateway: tuple[TestClient, Provider], body: bytes) -> None:
    client, provider = gateway
    r = client.post("/v1/chat/completions", content=body, headers={"Authorization": f"Bearer {KEY}"})
    assert error_of(r)[:2] == (400, "invalid_request") and r.headers["x-should-retry"] == "false"
    assert provider.sent == []


@pytest.mark.parametrize(
    "answer",
    [
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2,"prompt_tokens_details":[1]}}',
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":Infinity,"completion_tokens":1,"total_tokens":2}}',
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop",'
        '"logprobs":NaN}],"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}',
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok \\ud83d"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}',
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":"1200","completion_tokens":300.9,"total_tokens":7}}',
        '{"choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}',
    ],
)
def test_an_odd_answer_of_the_provider_is_a_provider_error_not_retried(tmp_path: Path, answer: str) -> None:
    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=answer.encode(), headers={"content-type": "application/json"})

    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(odd),
        look_up=inside,
    )
    with TestClient(app) as client:
        r = ask(client)
    assert error_of(r)[:2] == (502, "provider_error") and r.headers["x-should-retry"] == "false"


def test_the_usage_in_the_reply_is_the_counts_that_were_priced(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    provider.answer = {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 99, "extra": "anything"},
    }
    assert ask(client).json()["usage"] == {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "prompt_tokens_details": {"cached_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 0},
    }


def test_the_body_is_not_read_before_the_caller_is_known(tmp_path: Path) -> None:
    import asyncio

    from opentelemetry.trace import NoOpTracer

    from llm_gateway.call import Call
    from llm_gateway.call.check import Checker
    from llm_gateway.call.identify import Identifier
    from llm_gateway.errors import GatewayError
    from llm_gateway.frame import handle, stages
    from llm_gateway.published import PublishedSettings
    from llm_gateway.tokens import Tokens

    published = PublishedSettings(Verifier([PUBLIC]), tmp_path / "s", "test")
    assert published.offer(ORG, to_text(SIGNER.sign(ORG, 1, snapshot("test-model:8010"))))

    async def no_fetch(_: str) -> object:
        raise AssertionError("no token issuer is asked here")

    steps = stages(Identifier(published, "uae", Tokens(published, [], no_fetch)), check_step=Checker(published).run)
    read: list[str] = []

    def call_with(key: str) -> Call:
        call = Call("chat", "r", authorization=f"Bearer {key}", client_ip="10.0.0.5")

        async def body() -> None:
            read.append(key)
            call.too_large = True

        call.read_body = body
        return call

    for key, code in (("gw_uae_made-up", "invalid_key"), (KEY, "request_too_large")):
        with pytest.raises(GatewayError) as caught:
            asyncio.run(handle(call_with(key), steps, NoOpTracer()))
        assert caught.value.code == code
    assert read == [KEY]  # only the known caller's body was read


def test_both_output_limits_are_checked(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    r = ask(client, model="test-small", max_completion_tokens=10, max_tokens=999_999)
    assert provider.body()["max_tokens"] == 50 and provider.body()["max_completion_tokens"] == 10
    assert [w["field"] for w in r.json()["gateway"]["warnings"]] == ["max_tokens"]
    assert error_of(ask(client, OTHER_KEY, model="test-small", max_completion_tokens=10, max_tokens=999_999)) == (
        400,
        "model_mismatch",
        "max_tokens",
    )


@pytest.mark.parametrize(
    ("body", "param"),
    [
        ({"stream": "false"}, "stream"),
        ({"temperature": "0.5"}, "temperature"),
        ({"messages": [{"role": "user", "content": 5}]}, "messages.0.content"),
        ({"stop": 5}, "stop"),
        ({"tool_choice": 5}, "tool_choice"),
    ],
)
def test_values_of_the_wrong_kind_are_refused_by_their_own_field(
    gateway: tuple[TestClient, Provider], body: dict[str, Any], param: str
) -> None:
    client, provider = gateway
    assert error_of(ask(client, **body)) == (400, "invalid_request", param)
    assert provider.sent == []
    assert ask(client, temperature=1).status_code == 200  # a whole number is a number


def test_a_finish_reason_is_passed_on_as_the_provider_said_it(gateway: tuple[TestClient, Provider]) -> None:
    client, provider = gateway
    for reason in ("abort", "function_call", None):
        provider.answer = {
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": reason}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        assert ask(client).json()["choices"][0]["finish_reason"] == reason


def test_a_run_id_header_that_is_too_long_is_refused_as_in_the_body(gateway: tuple[TestClient, Provider]) -> None:
    client, _ = gateway
    assert error_of(ask(client, headers={"Gateway-Run-Id": "x" * 201})) == (400, "invalid_request", "Gateway-Run-Id")
    assert error_of(ask(client, gateway={"run_id": "x" * 201})) == (400, "invalid_request", "gateway.run_id")


# Found by the second look of the review ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi","x":1e400}]}',
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi"}],"response_format":{"type":"text","x":-1e999}}',
        b'{"model":"test-chat","messages":[{"role":"user","content":[{"type":["a"],"text":"hi"}]}]}',
        b'{"model":"test-chat","messages":[{"role":"user","content":"hi","type":{"a":1}}]}',
    ],
)
def test_numbers_too_large_and_odd_types_are_refused_not_a_crash(
    gateway: tuple[TestClient, Provider], body: bytes
) -> None:
    client, _ = gateway
    r = client.post("/v1/chat/completions", content=body, headers={"Authorization": f"Bearer {KEY}"})
    if r.status_code != 200:  # a part with a type that is no type is the provider's to read
        assert error_of(r)[:2] == (400, "invalid_request") and r.headers["x-should-retry"] == "false"


def test_an_unknown_field_is_named_even_when_it_is_called_like_a_kind_of_value(
    gateway: tuple[TestClient, Provider],
) -> None:
    client, _ = gateway
    for name in ("list", "a[b]"):
        fields = {"model": "test-chat", "messages": [{"role": "user", "content": PROMPT}], name: 1}
        r = client.post("/v1/chat/completions", json=fields, headers={"Authorization": f"Bearer {KEY}"})
        assert error_of(r) == (400, "unsupported_field", name)


def test_an_empty_run_id_counts_as_none_in_the_header_and_the_body(gateway: tuple[TestClient, Provider]) -> None:
    client, _ = gateway
    for r in (ask(client, headers={"Gateway-Run-Id": ""}), ask(client, gateway={"run_id": ""})):
        assert r.status_code == 200, r.text
        assert r.json()["gateway"]["run_id"]  # one is made


# Streamed answers, the time limits, and a caller who leaves (part 2 of step 1.19) -------------------------------

SHORT = TimeLimits(first_part=0.5, silence=0.3, whole=3.0)
COUNTS = {
    "prompt_tokens": 1000,
    "completion_tokens": 300,
    "total_tokens": 1300,
    "prompt_tokens_details": {"cached_tokens": 0},
    "completion_tokens_details": {"reasoning_tokens": 0},
}
COST = Decimal(1000) * Decimal("1.00") / 10**6 + Decimal(300) * Decimal("2.00") / 10**6  # test-chat: $1 in, $2 out
DONE = b"data: [DONE]\n\n"


def part(delta: dict[str, Any] | None = None, finish: str | None = None, usage: dict[str, Any] | None = None) -> bytes:
    body: dict[str, Any] = {
        "id": "chatcmpl-made-up",
        "object": "chat.completion.chunk",
        "created": 1798470000,
        "model": "name-at-the-provider",
        "choices": []
        if delta is None and finish is None
        else [{"index": 0, "delta": delta or {}, "finish_reason": finish}],
    }
    if usage is not None:
        body["usage"] = usage
    return b"data: " + json.dumps(body).encode() + b"\n\n"


WORDS: list[bytes | float] = [
    part({"role": "assistant", "content": "Made"}),
    part({"content": "-up"}),
    part({"content": " answer."}),
]
WHOLE: list[bytes | float] = [*WORDS, part(finish="stop"), part(usage=COUNTS), DONE]


class Streamer(Provider):
    """A made-up provider that also streams. A number in its parts is a pause in seconds."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[bytes | float] = list(WHOLE)
        self.wait = 0.0  # before the answer starts, also a normal one
        self.stopped = threading.Event()  # the Gateway hung up before the end
        self.ended = threading.Event()  # the provider's side of the call is over, one way or the other

    async def __call__(self, request: httpx.Request) -> httpx.Response:  # type: ignore[override]
        try:
            await asyncio.sleep(self.wait)
        except asyncio.CancelledError:
            self.stopped.set()
            self.ended.set()
            raise
        if not json.loads(request.content).get("stream") or self.status != 200:
            self.ended.set()
            return super().__call__(request)
        self.sent.append(request)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_Parts(self))


class _Parts(httpx.AsyncByteStream):
    def __init__(self, streamer: Streamer) -> None:
        self.streamer, self.finished = streamer, False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for p in self.streamer.parts:
            if isinstance(p, float):
                await asyncio.sleep(p)
            else:
                yield p
        self.finished = True

    async def aclose(self) -> None:
        if not self.finished:
            self.streamer.stopped.set()
        self.streamer.ended.set()


@pytest.fixture
def streaming(tmp_path: Path) -> Iterator[tuple[TestClient, Streamer]]:
    streamer = Streamer()
    streamer.answer = {
        "id": "chatcmpl-made-up",
        "object": "chat.completion",
        "created": 1798470000,
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "Made-up answer."}, "finish_reason": "stop"}
        ],
        "usage": COUNTS,
    }
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(streamer),
        look_up=inside,
        limits=SHORT,
    )
    with TestClient(app) as client:
        yield client, streamer


def events(r: Any) -> list[Any]:
    """What the Gateway streamed: each part as JSON, and "[DONE]" as itself."""
    assert r.headers["content-type"].startswith("text/event-stream")
    found: list[Any] = []
    for event in r.text.split("\n\n"):
        if event.strip():
            assert event.startswith("data: "), event
            data = event.removeprefix("data: ")
            found.append(data if data == "[DONE]" else json.loads(data))
    return found


# A stream that works -------------------------------------------------------------------------------------------


def test_a_stream_is_passed_on_part_by_part_and_its_last_part_carries_the_gateway_part(
    streaming: tuple[TestClient, Streamer],
) -> None:
    client, streamer = streaming
    r = ask(client, stream=True)
    assert r.status_code == 200, r.text
    got = events(r)
    assert got[-1] == "[DONE]"
    parts = got[:-1]
    assert "".join(c["choices"][0]["delta"].get("content", "") for c in parts if c["choices"]) == "Made-up answer."
    assert all(c["model"] == "test-chat" and c["object"] == "chat.completion.chunk" for c in parts)
    # Without include_usage, no usage part is sent: the gateway part rides on the last part, with the finish reason.
    assert all("usage" not in c for c in parts)
    last = parts[-1]
    assert last["choices"][0]["finish_reason"] == "stop"
    g = last["gateway"]
    assert g["request_id"] == r.headers["x-request-id"] and g["attempts"] == 1 and g["model"] == "test-chat"
    assert Decimal(g["cost"]["total_usd"]) == COST and g["cost"]["is_complete"] is True
    assert all("gateway" not in c for c in parts[:-1])
    assert r.headers["gateway-model"] == "test-chat"
    sent = streamer.body()
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True} and sent["store"] is False


def test_with_include_usage_the_last_part_has_the_priced_counts_and_the_gateway_part(
    streaming: tuple[TestClient, Streamer],
) -> None:
    client, _ = streaming
    parts = events(ask(client, stream=True, stream_options={"include_usage": True}))[:-1]
    last = parts[-1]
    assert last["choices"] == [] and last["usage"]["prompt_tokens"] == 1000 and last["usage"]["total_tokens"] == 1300
    assert Decimal(last["gateway"]["cost"]["total_usd"]) == COST
    assert parts[-2]["choices"][0]["finish_reason"] == "stop" and "gateway" not in parts[-2]


def test_a_stream_from_a_model_that_cannot_stream_is_always_refused(tmp_path: Path) -> None:
    snap = snapshot("test-model:8010")
    snap["models"][0]["supports_streaming"] = False
    provider = Provider()
    app = create_app(settings(tmp_path, {ORG: snap}), provider_transport=httpx.MockTransport(provider), look_up=inside)
    with TestClient(app) as client:
        assert error_of(ask(client, stream=True)) == (400, "model_mismatch", "stream")
        assert provider.sent == []
        assert ask(client).status_code == 200  # the same model answers normally


def test_stream_options_without_a_stream_are_refused(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming
    assert error_of(ask(client, stream_options={"include_usage": True})) == (400, "invalid_request", "stream_options")
    assert streamer.sent == []


def test_a_providers_refusal_before_the_stream_is_a_normal_error(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming
    streamer.status, streamer.headers = 429, {"retry-after": "3"}
    streamer.answer = {"error": {"message": f"Your prompt was: {PROMPT}"}}
    r = ask(client, stream=True)
    assert error_of(r)[:2] == (429, "provider_busy") and r.headers["retry-after"] == "3" and PROMPT not in r.text


# Streams that go wrong end with the right code -----------------------------------------------------------------


def ended_with(r: Any) -> str:
    """The code of the error part that ends a broken stream. Nothing may follow it, not even [DONE]."""
    assert r.status_code == 200
    got = events(r)
    assert "[DONE]" not in got, got
    error = got[-1]["error"]
    assert error["gateway"]["request_id"] == r.headers["x-request-id"] and error["gateway"]["should_retry"] is False
    assert PROMPT not in r.text
    code: str = error["code"]
    return code


def test_a_model_that_does_not_start_in_time_is_a_timeout_before_anything_is_sent(
    streaming: tuple[TestClient, Streamer],
) -> None:
    client, streamer = streaming
    streamer.wait = 2.0
    assert error_of(ask(client, stream=True))[:2] == (504, "timeout")
    assert streamer.stopped.wait(2)
    streamer.stopped.clear()
    assert error_of(ask(client))[:2] == (504, "timeout")  # a normal answer too: it is its own first part
    assert streamer.stopped.wait(2)


def test_a_stream_that_falls_silent_ends_with_timeout(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming
    streamer.parts = [*WORDS[:2], 1.5, *WHOLE[2:]]
    assert ended_with(ask(client, stream=True)) == "timeout"
    assert streamer.stopped.wait(2)


def test_a_stream_that_never_ends_stops_at_the_limit_for_the_whole_request(
    streaming: tuple[TestClient, Streamer],
) -> None:
    client, streamer = streaming
    streamer.parts = [WORDS[0], *[p for _ in range(40) for p in (0.2, part({"content": "."}))]]  # never done
    started = time.monotonic()
    assert ended_with(ask(client, stream=True)) == "timeout"
    assert time.monotonic() - started < SHORT.whole + 1


@pytest.mark.parametrize(
    "broken",
    [
        b"data: this is not JSON\n\n",
        b'data: {"choices": "not a list"}\n\n',
        b'data: {"error": {"message": "Your prompt was: ' + PROMPT.encode() + b'"}}\n\n',
    ],
)
def test_a_stream_that_breaks_ends_with_provider_error(streaming: tuple[TestClient, Streamer], broken: bytes) -> None:
    client, streamer = streaming
    streamer.parts = [*WORDS, broken, *WHOLE[3:]]
    assert ended_with(ask(client, stream=True)) == "provider_error"


def test_a_stream_that_is_cut_off_ends_with_provider_error(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming
    streamer.parts = WORDS[:2]  # no finish, no counts, no [DONE]
    assert ended_with(ask(client, stream=True)) == "provider_error"


def test_a_stream_without_token_counts_ends_with_provider_error(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming
    streamer.parts = [*WORDS, part(finish="stop"), DONE]
    assert ended_with(ask(client, stream=True)) == "provider_error"


# A caller who leaves -------------------------------------------------------------------------------------------


@contextmanager
def running(app: Any) -> Iterator[str]:
    """A real server for this app, on a free port of this computer: its address."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    started = time.monotonic()
    while not server.started:
        assert time.monotonic() - started < 10
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


def recording(monkeypatch: pytest.MonkeyPatch, wait: float = 0.0) -> tuple[list[Call], threading.Event]:
    """Step 9 keeps each call it records, after `wait` seconds, as a real record step may take a moment."""
    recorded: list[Call] = []
    done = threading.Event()

    async def record(call: Call) -> None:
        await asyncio.sleep(wait)
        recorded.append(call)
        done.set()

    monkeypatch.setattr("llm_gateway.call.record.run", record)
    return recorded, done


@pytest.fixture
def served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[str, Streamer, list[Call], threading.Event]]:
    """A real Gateway server, whose step 9 keeps each call it records."""
    recorded, done = recording(monkeypatch)
    streamer = Streamer()
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(streamer),
        look_up=inside,
        limits=TimeLimits(first_part=5, silence=5, whole=10),
    )
    with running(app) as url:
        yield f"{url}/v1/chat/completions", streamer, recorded, done


def body(**fields: Any) -> dict[str, Any]:
    return {"model": "test-chat", "messages": [{"role": "user", "content": PROMPT}], **fields}


def test_a_caller_who_leaves_a_stream_stops_the_model_and_what_was_used_is_counted(
    served: tuple[str, Streamer, list[Call], threading.Event],
) -> None:
    url, streamer, recorded, done = served
    streamer.parts = [*WORDS[:2], 3.0, *WHOLE[2:]]
    with httpx.stream("POST", url, json=body(stream=True), headers={"Authorization": f"Bearer {KEY}"}) as r:
        assert r.status_code == 200
        next(r.iter_bytes())  # the first part arrived; then the caller goes away
    assert streamer.stopped.wait(2), "the Gateway must hang up on the provider"
    assert done.wait(5)
    call = recorded[0]
    assert call.answer is not None and call.answer.usage.estimated
    # What was sent on is counted from its text, about 4 bytes a token, as the provider gives no counts then.
    assert call.answer.usage.output_tokens == 2 and call.answer.usage.input_tokens > 0
    assert call.cost is not None and call.cost.is_complete is False and call.error is None


def test_a_caller_who_leaves_while_waiting_stops_the_model_call(
    served: tuple[str, Streamer, list[Call], threading.Event],
) -> None:
    url, streamer, recorded, done = served
    streamer.wait = 3.0
    with pytest.raises(httpx.ReadTimeout):
        httpx.post(url, json=body(), headers={"Authorization": f"Bearer {KEY}"}, timeout=0.5)
    assert streamer.stopped.wait(2), "the Gateway must stop waiting for the provider"
    assert done.wait(5) and recorded[0].error is None and recorded[0].answer is None


def test_after_a_stream_ends_the_call_is_recorded_with_its_exact_counts(
    served: tuple[str, Streamer, list[Call], threading.Event],
) -> None:
    url, _, recorded, done = served
    r = httpx.post(url, json=body(stream=True), headers={"Authorization": f"Bearer {KEY}"})
    assert r.status_code == 200 and r.text.endswith("data: [DONE]\n\n")
    assert done.wait(5)
    call = recorded[0]
    assert call.answer is not None and not call.answer.usage.estimated and call.answer.usage.output_tokens == 300
    assert call.cost is not None and call.cost.total_usd == COST


# The official library, against the real test model -------------------------------------------------------------


def test_the_official_library_streams_an_answer_with_its_exact_cost(real: Callable[..., openai.OpenAI]) -> None:
    chunks = list(
        real().chat.completions.create(
            model="test-small",
            messages=[{"role": "user", "content": "Hello, test model."}],
            max_completion_tokens=40,
            stream=True,
            stream_options={"include_usage": True},
        )
    )
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    last = chunks[-1]
    assert text and last.usage is not None and last.usage.completion_tokens > 0
    gateway: dict[str, Any] = last.to_dict()["gateway"]  # type: ignore[assignment]
    expected = (
        Decimal(last.usage.prompt_tokens) * Decimal("0.10") + Decimal(last.usage.completion_tokens) * Decimal("0.40")
    ) / 10**6
    assert Decimal(gateway["cost"]["total_usd"]) == expected and gateway["model"] == "test-small"


def test_the_official_library_raises_the_error_that_ends_a_cut_off_stream(real: Callable[..., openai.OpenAI]) -> None:
    stream = real().chat.completions.create(
        model="test-chat", messages=[{"role": "user", "content": "Tell me a story [test:cut-off]"}], stream=True
    )
    with pytest.raises(openai.APIError) as ended:
        list(stream)
    assert ended.value.code == "provider_error"


# Time the Gateway adds -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_the_gateway_adds_under_30_ms_for_95_of_100_calls(streaming: tuple[TestClient, Streamer], stream: bool) -> None:
    """The made-up provider answers at once, so the whole time of a call is time the Gateway added."""
    client, _ = streaming
    for _ in range(20):  # warm up
        ask(client, stream=stream)
    took = []
    for _ in range(100):
        started = time.perf_counter()
        r = ask(client, stream=stream)
        took.append(time.perf_counter() - started)
        assert r.status_code == 200
    took.sort()
    print(f"95% of calls took up to {took[94] * 1000:.1f} ms")
    assert took[94] < 0.030, f"95% of calls took up to {took[94] * 1000:.1f} ms"


# Found by the review of part 2 -----------------------------------------------------------------------------------


def test_a_caller_who_leaves_a_stream_stops_a_real_provider_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real streaming server as the provider: it notes when the Gateway's connection to it closes."""
    from starlette.applications import Starlette
    from starlette.responses import StreamingResponse
    from starlette.routing import Route

    closed: list[float] = []

    async def parts() -> AsyncIterator[bytes]:
        try:
            for p in WORDS[:2]:
                assert isinstance(p, bytes)
                yield p
            await asyncio.sleep(5)
            for p in WHOLE[2:]:
                assert isinstance(p, bytes)
                yield p
        finally:
            closed.append(time.monotonic())

    async def chat(_: Any) -> StreamingResponse:
        return StreamingResponse(parts(), media_type="text/event-stream")

    provider = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"])])
    recorded, done = recording(monkeypatch)
    with running(provider) as provider_url:
        app = create_app(settings(tmp_path, {ORG: snapshot(provider_url.removeprefix("http://"))}))
        with running(app) as url:
            headers = {"Authorization": f"Bearer {KEY}"}
            with httpx.stream("POST", f"{url}/v1/chat/completions", json=body(stream=True), headers=headers) as r:
                assert r.status_code == 200
                next(r.iter_bytes())
                left = time.monotonic()
            assert done.wait(5)
            while not closed and time.monotonic() - left < 4:  # the provider notices a moment later
                time.sleep(0.05)
            assert closed and closed[0] - left < 1.5, "the provider must be stopped at once, not at its end"
    call = recorded[0]
    assert call.answer is not None and call.answer.usage.estimated and call.cost is not None


def test_a_caller_who_stops_reading_still_ends_at_the_limit_for_the_whole_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded, done = recording(monkeypatch)
    streamer = Streamer()
    streamer.parts = [part({"content": "x" * 60_000}) for _ in range(300)]
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(streamer),
        look_up=inside,
        limits=TimeLimits(first_part=2, silence=1, whole=2),
    )
    with running(app) as url:
        headers = {"Authorization": f"Bearer {KEY}"}
        asked = time.monotonic()
        with httpx.stream("POST", f"{url}/v1/chat/completions", json=body(stream=True), headers=headers) as r:
            reading = r.iter_bytes()  # kept, as a reader thrown away closes the connection
            next(reading)  # and then no more reading, while the connection stays open
            assert done.wait(6), "the call must end at its limit, also for a caller who does not read"
            assert streamer.stopped.is_set() and recorded[0].error == "timeout"
            # Soon after, the connection itself is closed, so a caller who never reads holds nothing.
            time.sleep(2 + STREAM_GRACE + 1 - (time.monotonic() - asked))
            with pytest.raises(httpx.HTTPError):
                for _ in reading:
                    pass


def test_a_caller_who_leaves_while_the_call_is_recorded_does_not_stop_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _recorded, done = recording(monkeypatch, wait=1.0)
    streamer = Streamer()
    streamer.answer = {
        "id": "chatcmpl-made-up",
        "object": "chat.completion",
        "created": 1798470000,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Made-up."}, "finish_reason": "stop"}],
        "usage": COUNTS,
    }
    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(streamer),
        look_up=inside,
    )
    with running(app) as url:
        with pytest.raises(httpx.ReadTimeout):
            httpx.post(
                f"{url}/v1/chat/completions", json=body(), headers={"Authorization": f"Bearer {KEY}"}, timeout=0.4
            )
        assert done.wait(3), "steps 8 and 9 must run to their end, also when the caller has left"


def test_with_two_choices_the_text_of_each_comes_in_its_own_order(streaming: tuple[TestClient, Streamer]) -> None:
    client, streamer = streaming

    def choices(*given: tuple[int, str | None, str | None]) -> bytes:
        found = [{"index": i, "delta": {"content": t} if t else {}, "finish_reason": f} for i, t, f in given]
        return (
            b"data: "
            + json.dumps({"id": "c", "object": "chat.completion.chunk", "created": 1, "choices": found}).encode()
            + b"\n\n"
        )

    streamer.parts = [
        choices((0, "one", None), (1, "one ", None)),
        choices((0, None, "stop"), (1, "two ", None)),
        choices((1, "three", None)),
        choices((1, None, "stop")),
        part(usage=COUNTS),
        DONE,
    ]
    got = [c for c in events(ask(client, stream=True, n=2))[:-1]]
    second = "".join(ch["delta"].get("content", "") for c in got for ch in c["choices"] if ch["index"] == 1)
    assert second == "one two three"


def test_looking_up_the_providers_address_counts_within_the_time_limit(tmp_path: Path) -> None:
    async def slow(host: str, port: int) -> list[str]:
        await asyncio.sleep(3)
        return ["10.0.0.9"]

    app = create_app(
        settings(tmp_path, {ORG: snapshot("test-model:8010")}),
        provider_transport=httpx.MockTransport(Streamer()),
        look_up=slow,
        limits=SHORT,
    )
    with TestClient(app) as client:
        started = time.monotonic()
        assert error_of(ask(client))[:2] == (504, "timeout")
        assert time.monotonic() - started < 1.5
