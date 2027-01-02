"""Step 1.21, part 1: Microsoft Foundry, with a key, tested with recorded answers.

One Foundry resource holds models of several makers. GPT speaks OpenAI's formats under /openai/v1 and Claude
speaks Anthropic's under /anthropic/v1, on the same address; the key goes in the api-key header. Azure names each
resource freely, so its address does not show where it runs: no region file lists a pattern for it, and a copy's
owner adds each resource's exact address after checking where it runs. This test does that in its own region file.
"""

import json
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from made_up import (
    KEY,
    ORG,
    PROJECT,
    PROMPT,
    account,
    deployment,
    error_of,
    model,
    price,
    settings,
    snapshot,
)
from pydantic import SecretStr
from test_anthropic import IMAGE, MESSAGE, STREAM, TOOL
from test_responses import answer as a_response

from llm_gateway.adapters.registry import ADAPTERS
from llm_gateway.app import create_app
from llm_shared.provider_route import SPOKEN
from llm_shared.secret_store import open_store

HOST = "example-trading-uae.services.ai.azure.com"  # a made-up resource
PLACE = "made-up-foundry-uaenorth"  # approved by this copy's owner after checking where the resource runs
GPT, CLAUDE, EMBED = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
FOUNDRY, ELSEWHERE = uuid.uuid4(), uuid.uuid4()
SECRET = "-".join(("azure", "made", "up", "key", "9012"))  # made up, in pieces so no scanner takes it
CHAT_ANSWER = {
    "id": "chatcmpl-made-up",
    "object": "chat.completion",
    "created": 1798470000,
    "model": "gpt-deployment",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "Made-up answer."}, "finish_reason": "stop"}],
    "usage": {
        "prompt_tokens": 1200,
        "completion_tokens": 300,
        "total_tokens": 1500,
        "prompt_tokens_details": {"cached_tokens": 200},
        "completion_tokens_details": {"reasoning_tokens": 0},
    },
}


class Foundry:
    """A made-up Foundry resource: each format at its own path, answered as recorded."""

    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        body = json.loads(request.content)
        path = request.url.path
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": "content_filter", "message": PROMPT}})
        if path == "/anthropic/v1/messages":
            if body.get("stream"):
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=STREAM)
            return httpx.Response(200, json=MESSAGE)
        if path == "/openai/v1/chat/completions":
            return httpx.Response(200, json=CHAT_ANSWER)
        if path == "/openai/v1/responses":
            return httpx.Response(200, json=a_response())
        if path == "/openai/v1/embeddings":
            data = [{"object": "embedding", "index": 0, "embedding": [0.5, -0.25]}]
            return httpx.Response(200, json={"object": "list", "data": data, "usage": {"prompt_tokens": 40}})
        return httpx.Response(404, json={"error": {"code": "404", "message": "Resource not found"}})

    def body(self, n: int = -1) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.sent[n].content)
        return found


def foundry_snapshot(ref: str) -> dict[str, Any]:
    snap = snapshot("x")
    able = {"supports_tools": True, "input_media": ["text", "image"], "reasoning_levels": ["low", "medium", "high"]}
    snap["models"] += [
        model(GPT, "foundry-gpt", provider="openai", **able),
        model(CLAUDE, "foundry-claude", provider="anthropic", **able),
        model(EMBED, "foundry-embed", provider="openai", kind="embedding", vector_space="foundry-space"),
    ]
    fields = {"connection_type": "azure_foundry", "sign_in_method": "api_key", "base_path": ""}
    snap["accounts"] += [
        account(HOST, FOUNDRY, is_self_hosted=False, plain_http=False, vault_ref=ref, **fields),
        account("another-resource.services.ai.azure.com", ELSEWHERE, is_self_hosted=False, plain_http=False, **fields),
    ]
    at = {"processing_location": PLACE}
    snap["deployments"] += [
        deployment(GPT, "gpt-deployment", FOUNDRY, accepts_formats=["chat_completions", "responses"], **at),
        deployment(CLAUDE, "claude-deployment", FOUNDRY, accepts_formats=["messages"], **at),
        deployment(EMBED, "embed-deployment", FOUNDRY, accepts_formats=["embeddings"], **at),
    ]
    snap["project_models"] += [
        {"project_id": str(PROJECT), "model_id": str(m), "expires_at": None} for m in (GPT, CLAUDE, EMBED)
    ]
    snap["prices"] += [
        price(GPT, "1.00", "2.00", more={"cached_input_token": "0.50"}),
        price(CLAUDE, "4.00", "20.00", more={"cached_input_token": "0.20", "cache_write_token": "5.00"}),
        price(EMBED, "0.02", "0.00"),
    ]
    return snap


def own_region_file(text: str) -> str:
    """The copy's own region file, with its resource's exact address and the place it runs."""
    text = text.replace("provider_hosts = [\n", f'provider_hosts = [\n  "{HOST}",\n', 1)
    return text + (
        f'\n[[approved_locations]]\ncode = "{PLACE}"\ndescription = "A made-up Foundry resource"\n'
        'checked_at = 2027-01-02\nsource_url = "https://learn.microsoft.com/en-us/azure/foundry/"\n'
    )


async def public(host: str, port: int) -> list[str]:
    return ["20.74.0.9"] if host.endswith(".services.ai.azure.com") else []  # nothing connects to it


@pytest.fixture
def foundry(tmp_path: Path) -> Iterator[tuple[TestClient, Foundry]]:
    provider = Foundry()
    plain = settings(tmp_path, {})
    ref = open_store(plain, writable=True).put("provider-account-made-up", SecretStr(SECRET))
    made = settings(tmp_path, {ORG: foundry_snapshot(str(ref))}, own_file=own_region_file)
    app = create_app(made, provider_transport=httpx.MockTransport(provider), look_up=public)
    with TestClient(app) as client:
        yield client, provider


def call(client: TestClient, path: str, **body: Any) -> Any:
    return client.post(path, json=body, headers={"Authorization": f"Bearer {KEY}"})


def chat(client: TestClient, name: str, **body: Any) -> Any:
    return call(client, "/v1/chat/completions", model=name, messages=[{"role": "user", "content": PROMPT}], **body)


def test_gpt_is_reached_at_its_own_path_with_the_key_in_azures_header(foundry: tuple[TestClient, Foundry]) -> None:
    client, provider = foundry
    r = chat(client, "foundry-gpt")
    assert r.status_code == 200, r.text
    sent = provider.sent[-1]
    assert sent.url.scheme == "https" and sent.url.path == "/openai/v1/chat/completions"
    assert sent.extensions["sni_hostname"] == HOST and sent.headers["host"] == HOST
    assert sent.headers["api-key"] == SECRET and "authorization" not in sent.headers
    assert "anthropic-version" not in sent.headers and "api-version" not in str(sent.url)
    assert provider.body()["model"] == "gpt-deployment"  # Foundry knows a model by its deployment's name
    assert r.json()["usage"]["prompt_tokens"] == 1200 and all(
        w["code"] != "format_converted" for w in r.json()["gateway"]["warnings"]
    )
    cost = Decimal(r.json()["gateway"]["cost"]["total_usd"])
    assert cost == (Decimal(1000) * 1 + Decimal(200) * Decimal("0.50") + Decimal(300) * 2) / 10**6


def test_the_responses_format_and_embeddings_have_their_own_paths(foundry: tuple[TestClient, Foundry]) -> None:
    client, provider = foundry
    r = call(client, "/v1/responses", model="foundry-gpt", input=PROMPT)
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/openai/v1/responses"
    r = call(client, "/v1/embeddings", model="foundry-embed", input="A short made-up text.")
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/openai/v1/embeddings"
    assert provider.body()["model"] == "embed-deployment"


def test_claude_on_the_same_resource_speaks_anthropics_format(foundry: tuple[TestClient, Foundry]) -> None:
    client, provider = foundry
    r = chat(client, "foundry-claude", max_completion_tokens=500)
    assert r.status_code == 200, r.text
    sent = provider.sent[-1]
    assert sent.url.path == "/anthropic/v1/messages" and sent.headers["host"] == HOST
    # Claude reads the key where Anthropic does, GPT where Azure does: the same key, in the header each expects.
    assert sent.headers["x-api-key"] == SECRET and "api-key" not in sent.headers and "authorization" not in sent.headers
    assert sent.headers["anthropic-version"] == "2026-10-21"
    body = provider.body()
    assert body["model"] == "claude-deployment" and body["max_tokens"] == 500
    assert "inference_geo" not in body  # where it runs is the resource's own setting
    assert r.json()["usage"]["prompt_tokens"] == 1300  # Anthropic's counts, with the cache added back
    cost = Decimal(r.json()["gateway"]["cost"]["total_usd"])
    assert cost == (Decimal(1000) * 4 + Decimal(200) * Decimal("0.20") + Decimal(100) * 5 + Decimal(300) * 20) / 10**6


def test_claude_streams_through_foundry_as_well(foundry: tuple[TestClient, Foundry]) -> None:
    client, _ = foundry
    r = chat(client, "foundry-claude", stream=True)
    assert r.status_code == 200, r.text
    assert r.text.rstrip().endswith("data: [DONE]")
    assert "The invoice shows " in r.text


def test_a_responses_request_reaches_claude_through_the_chat_format(foundry: tuple[TestClient, Foundry]) -> None:
    client, provider = foundry
    r = call(client, "/v1/responses", model="foundry-claude", input=PROMPT)
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/anthropic/v1/messages"
    assert r.json()["usage"]["input_tokens"] == 1300


def test_a_refusal_by_azures_content_filter_is_the_callers_request(foundry: tuple[TestClient, Foundry]) -> None:
    client, provider = foundry
    provider.status = 400
    r = chat(client, "foundry-gpt")
    assert error_of(r)[:2] == (400, "invalid_request")
    assert PROMPT not in r.text


def test_a_resource_the_region_file_does_not_list_is_never_called(tmp_path: Path) -> None:
    """Another resource of the same cloud is not allowed because its name looks alike: only exact addresses."""
    provider = Foundry()
    snap = foundry_snapshot("")
    for d in snap["deployments"]:
        if d["model_id"] == str(GPT):
            d["account_id"] = str(ELSEWHERE)
    made = settings(tmp_path, {ORG: snap}, own_file=own_region_file)
    app = create_app(made, provider_transport=httpx.MockTransport(provider), look_up=public)
    with TestClient(app) as client:
        assert error_of(chat(client, "foundry-gpt"))[:2] == (503, "no_healthy_route")
    assert provider.sent == []


def test_the_gateway_speaks_exactly_the_formats_control_lets_a_connected_model_list() -> None:
    """Control refuses a connected model none of whose formats its account speaks; the Gateway must then speak
    every format Control allows, and no other."""
    assert set(ADAPTERS) == set(SPOKEN)
    for connection, spoken in SPOKEN.items():
        assert {a.wire for adapters in ADAPTERS[connection].values() for a in adapters} == spoken, connection


@pytest.mark.parametrize(
    ("name", "path"), [("foundry-gpt", "/openai/v1/chat/completions"), ("foundry-claude", "/anthropic/v1/messages")]
)
def test_the_same_request_with_an_image_and_a_tool_reaches_both_makers(
    foundry: tuple[TestClient, Foundry], name: str, path: str
) -> None:
    client, provider = foundry
    content = [{"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": IMAGE}}]
    r = call(client, "/v1/chat/completions", model=name, messages=[{"role": "user", "content": content}], tools=[TOOL])
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == path
    sent = json.dumps(provider.body())
    assert IMAGE.split(",")[1] in sent and "get_rate" in sent
