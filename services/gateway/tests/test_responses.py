"""Step 1.20: the Responses format and embeddings, through the nine steps.

A made-up provider shows exactly what the Gateway sends and how it reads each answer. The built-in test model,
running for real, shows that the official OpenAI library gets real answers, and checks every event of a stream.
"""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from made_up import (
    EMBED,
    KEY,
    ORG,
    OTHER_KEY,
    PROJECT,
    PROMPT,
    ROOT,
    TOOLS,
    deployment,
    inside,
    model,
    price,
    settings,
    snapshot,
)

from conftest import TestModelServer, _free_port
from llm_gateway.app import create_app
from llm_gateway.chat_request import EmbeddingRequest, ResponseRequest
from llm_gateway.limits import TimeLimits

COUNTS = {
    "input_tokens": 1000,
    "input_tokens_details": {"cached_tokens": 0},
    "output_tokens": 300,
    "output_tokens_details": {"reasoning_tokens": 0},
    "total_tokens": 1300,
}
COST = (Decimal(1000) * Decimal("1.00") + Decimal(300) * Decimal("2.00")) / 10**6  # test-chat: $1 in, $2 out
BOTH = uuid.uuid4()  # a model with tools and reasoning together
OTHER_SPACE = uuid.uuid4()
CHAT_ONLY, RESPONSES_ONLY = uuid.uuid4(), uuid.uuid4()  # models whose provider speaks one of the two formats
ABLE = {"supports_tools": True, "input_media": ["text", "image", "audio", "file"], "reasoning_levels": ["low", "high"]}
TO_CHAT = {"code": "format_converted", "field": "model", "asked_for": "responses", "used": "chat_completions"}
TO_RESPONSES = {"code": "format_converted", "field": "model", "asked_for": "chat_completions", "used": "responses"}


def answer(text: str = "Made-up answer.", **fields: Any) -> dict[str, Any]:
    return {
        "id": "resp_made_up",
        "object": "response",
        "created_at": 1798470000,
        "status": "completed",
        "model": "name-at-the-provider",
        "output": [
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "store": False,
        "usage": COUNTS,
        **fields,
    }


def event(kind: str, n: int, **fields: Any) -> bytes:
    data = {"type": kind, "sequence_number": n, **fields}
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode()


def whole_stream() -> list[bytes | float]:
    """The events of OpenAI's Responses stream for one short answer, in order."""
    done = answer()
    start: dict[str, Any] = {**done, "status": "in_progress", "output": [], "usage": None}
    item = {"id": "msg_1", "type": "message", "role": "assistant", "status": "in_progress", "content": []}
    text_part = {"type": "output_text", "text": "", "annotations": []}
    where = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
    return [
        event("response.created", 0, response=start),
        event("response.in_progress", 1, response=start),
        event("response.output_item.added", 2, output_index=0, item=item),
        event("response.content_part.added", 3, **where, part=text_part),
        event("response.output_text.delta", 4, **where, delta="Made-up", logprobs=[]),
        event("response.output_text.delta", 5, **where, delta=" answer.", logprobs=[]),
        event("response.output_text.done", 6, **where, text="Made-up answer.", logprobs=[]),
        event("response.content_part.done", 7, **where, part={**text_part, "text": "Made-up answer."}),
        event("response.output_item.done", 8, output_index=0, item=done["output"][0]),
        event("response.completed", 9, response=done),
    ]


def chat_answer(**message: Any) -> dict[str, Any]:
    return {
        "id": "chatcmpl-made-up",
        "object": "chat.completion",
        "created": 1798470000,
        "model": "name-at-the-provider",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Made-up answer.", **message},
                "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
            }
        ],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 300, "total_tokens": 1300},
    }


def chunk(delta: dict[str, Any] | None, finish: str | None = None, **more: Any) -> bytes:
    choices = [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}]
    data = {"id": "chatcmpl-made-up", "object": "chat.completion.chunk", "created": 1798470000, "model": "m"}
    return f"data: {json.dumps({**data, 'choices': choices, **more})}\n\n".encode()


CALL = {"id": "call_1", "type": "function", "function": {"name": "look_up_order", "arguments": ""}}
CHAT_STREAM: list[bytes | float] = [
    chunk({"role": "assistant", "content": ""}),
    chunk({"content": "Made-up"}),
    chunk({"content": " answer."}),
    chunk({"tool_calls": [{"index": 0, **CALL}]}),
    chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"order": '}}]}),
    chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"1001"}'}}]}),
    chunk({}, "tool_calls"),
    chunk(None, usage={"prompt_tokens": 1000, "completion_tokens": 300, "total_tokens": 1300}),
    b"data: [DONE]\n\n",
]


class Provider:
    """A made-up provider of both formats and of embeddings. A number in the parts of a stream is a pause."""

    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []
        self.status = 200
        self.answer: dict[str, Any] = answer()
        self.parts: list[bytes | float] = whole_stream()
        self.chat: dict[str, Any] = chat_answer()
        self.chat_parts = CHAT_STREAM
        self.vectors: dict[str, Any] | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        body = json.loads(request.content)
        if request.url.path.endswith("/chat/completions"):
            if body.get("stream"):
                return httpx.Response(
                    200, headers={"content-type": "text/event-stream"}, stream=_Parts(self.chat_parts)
                )
            return httpx.Response(self.status, json=self.chat)
        if request.url.path.endswith("/embeddings"):
            given = body["input"]
            texts = given if isinstance(given, list) and given and not isinstance(given[0], int) else [given]
            vector: Any = "AAAAPwAAgL4=" if body.get("encoding_format") == "base64" else [0.5, -0.25]
            made = {
                "object": "list",
                "model": body["model"],
                "data": [{"object": "embedding", "index": i, "embedding": vector} for i in range(len(texts))],
                "usage": {"prompt_tokens": 40, "total_tokens": 40},
            }
            return httpx.Response(self.status, json=self.vectors or made)
        if body.get("stream") and self.status == 200:
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_Parts(self.parts))
        return httpx.Response(self.status, json=self.answer)

    def body(self, n: int = -1) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.sent[n].content)
        return found


class _Parts(httpx.AsyncByteStream):
    def __init__(self, parts: list[bytes | float]) -> None:
        self.parts = parts

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for p in self.parts:
            if isinstance(p, float):
                await asyncio.sleep(p)
            else:
                yield p


def snap(**changes: Any) -> dict[str, Any]:
    s = snapshot("test-model:8010")
    s["models"] += [
        model(BOTH, "tool-thinker", supports_tools=True, reasoning_levels=["low", "high"]),
        model(OTHER_SPACE, "other-embed", kind="embedding", vector_space="other-space"),
    ]
    for m in s["models"]:
        if m["id"] == str(EMBED):
            m["vector_space"], m["context_tokens"] = "test-space", 100
    s["deployments"] += [
        deployment(BOTH, "test-chat"),
        deployment(OTHER_SPACE, "test-embed", accepts_formats=["embeddings"]),
    ]
    one_format(s)
    s["project_models"] += [
        {"project_id": str(PROJECT), "model_id": str(m), "expires_at": None} for m in (BOTH, OTHER_SPACE)
    ]
    s["prices"] += [price(EMBED, "0.02", "0.00")]
    s.update(changes)
    return s


def one_format(s: dict[str, Any]) -> None:
    """Adds chat-only and responses-only: test-chat, at a provider that speaks only one of the two formats."""
    s["models"] += [model(CHAT_ONLY, "chat-only", **ABLE), model(RESPONSES_ONLY, "responses-only", **ABLE)]
    s["deployments"] += [
        deployment(CHAT_ONLY, "test-chat", accepts_formats=["chat_completions"]),
        deployment(RESPONSES_ONLY, "test-chat", accepts_formats=["responses"]),
    ]
    s["project_models"] += [
        {"project_id": str(PROJECT), "model_id": str(m), "expires_at": None} for m in (CHAT_ONLY, RESPONSES_ONLY)
    ]
    s["prices"] += [price(CHAT_ONLY, "1.00", "2.00"), price(RESPONSES_ONLY, "1.00", "2.00")]


@pytest.fixture
def made(tmp_path: Path) -> Iterator[tuple[TestClient, Provider]]:
    provider = Provider()
    app = create_app(
        settings(tmp_path, {ORG: snap()}),
        provider_transport=httpx.MockTransport(provider),
        look_up=inside,
        limits=TimeLimits(first_part=0.5, silence=0.3, whole=3.0),
    )
    with TestClient(app) as client:
        yield client, provider


def respond(client: TestClient, key: str = KEY, **body: Any) -> Any:
    fields = {"model": "test-chat", "input": PROMPT, **body}
    return client.post("/v1/responses", json=fields, headers={"Authorization": f"Bearer {key}"})


def embed(client: TestClient, key: str = KEY, **body: Any) -> Any:
    fields = {"model": "test-embed", "input": ["First text", "Second text"], **body}
    return client.post("/v1/embeddings", json=fields, headers={"Authorization": f"Bearer {key}"})


def error_of(r: Any) -> tuple[int, str, str | None]:
    e = r.json()["error"]
    return r.status_code, e["code"], e["param"]


def events_of(r: Any) -> list[dict[str, Any]]:
    """What the Gateway streamed: each event's data, checked against its own event line."""
    assert r.headers["content-type"].startswith("text/event-stream")
    found = []
    for block in r.text.split("\n\n"):
        if block.strip():
            lines = dict(line.split(": ", 1) for line in block.split("\n"))
            data = json.loads(lines["data"])
            assert lines.get("event") == data["type"], block
            found.append(data)
    return found


# The Responses format ------------------------------------------------------------------------------------------


def test_a_response_comes_back_with_its_gateway_part_and_exact_cost(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    r = respond(client, metadata={"ticket": "made-up"})
    assert r.status_code == 200, r.text
    reply = r.json()
    assert reply["object"] == "response" and reply["model"] == "test-chat" and reply["store"] is False
    assert reply["output"][0]["content"][0]["text"] == "Made-up answer."
    assert reply["usage"]["input_tokens"] == 1000 and reply["usage"]["total_tokens"] == 1300
    g = reply["gateway"]
    assert g["request_id"] == r.headers["x-request-id"] and g["model"] == "test-chat" and g["attempts"] == 1
    assert Decimal(g["cost"]["total_usd"]) == COST and g["cost"]["is_complete"] is True
    assert {"code": "value_removed", "field": "metadata", "asked_for": None, "used": None} in g["warnings"]
    assert r.headers["gateway-model"] == "test-chat"
    sent = provider.body()
    assert provider.sent[-1].url.path == "/v1/responses"
    assert sent["store"] is False and sent["model"] == "test-chat" and sent["input"] == PROMPT
    assert not {"gateway", "metadata", "user"} & set(sent)


@pytest.mark.parametrize(
    "asked",
    [
        {"store": True},
        {"previous_response_id": "resp_1"},
        {"conversation": "conv_1"},
        {"background": True},
        {"tools": [{"type": "web_search"}]},
        {"tools": [{"type": "code_interpreter", "container": {"type": "auto"}}]},
    ],
)
def test_what_needs_the_provider_to_keep_or_run_things_is_refused(
    made: tuple[TestClient, Provider], asked: dict[str, Any]
) -> None:
    client, provider = made
    assert error_of(respond(client, **asked))[:2] == (400, "unsupported_field")
    assert provider.sent == []


def test_tools_together_with_reasoning_reach_a_model_that_has_both(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    tool = {"type": "function", "name": "look_up_order", "parameters": {"type": "object", "properties": {}}}
    r = respond(client, model="tool-thinker", tools=[tool], reasoning={"effort": "high"})
    assert r.status_code == 200, r.text
    sent = provider.body()
    assert sent["tools"] == [tool] and sent["reasoning"] == {"effort": "high"}


def test_a_response_is_fitted_to_the_model_as_the_project_says(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    r = respond(client, model="test-small", max_output_tokens=400)
    assert r.status_code == 200, r.text
    assert provider.body()["max_output_tokens"] == 50
    assert {"code": "value_reduced", "field": "max_output_tokens", "asked_for": "400", "used": "50"} in r.json()[
        "gateway"
    ]["warnings"]
    respond(client)
    assert provider.body()["max_output_tokens"] == 4000  # the project's 8,000, at most the model's
    assert error_of(respond(client, OTHER_KEY, model="test-small", max_output_tokens=400)) == (
        400,
        "model_mismatch",
        "max_output_tokens",
    )
    r = respond(client, model="thinking-chat", reasoning={"effort": "high", "summary": "auto"})
    assert provider.body()["reasoning"] == {"effort": "medium", "summary": "auto"}
    assert error_of(respond(client, OTHER_KEY, model="thinking-chat", reasoning={"effort": "high"}))[1] == (
        "model_mismatch"
    )


def test_tools_pictures_and_long_input_the_model_cannot_take_are_refused(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    tool = {"type": "function", "name": "look_up_order", "parameters": {}}
    assert error_of(respond(client, tools=[tool])) == (400, "model_mismatch", "tools")
    picture = [{"role": "user", "content": [{"type": "input_image", "image_url": "https://example.org/a.png"}]}]
    assert error_of(respond(client, input=picture)) == (400, "model_mismatch", "input")
    assert respond(client, model="tool-chat", input=picture).status_code == 200  # TOOLS takes images
    long = "x" * (32000 * 4 + 8)
    assert error_of(respond(client, input="Hi", instructions=long)) == (400, "context_too_long", "input")
    assert len(provider.sent) == 1
    assert TOOLS  # the model of tool-chat


def test_a_model_of_another_kind_does_not_answer_in_this_format(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    assert error_of(respond(client, model="test-embed"))[:2] == (400, "invalid_request")
    assert error_of(embed(client, model="test-chat"))[:2] == (400, "invalid_request")
    assert provider.sent == []


@pytest.mark.parametrize(
    "odd",
    [
        {"output": "not a list"},
        {"usage": None},
        {"usage": {**COUNTS, "output_tokens": 1.5}},
        {"usage": {**COUNTS, "input_tokens_details": {"cached_tokens": 5000}}},
        {"object": "chat.completion"},
    ],
)
def test_an_odd_response_of_the_provider_is_a_provider_error(
    made: tuple[TestClient, Provider], odd: dict[str, Any]
) -> None:
    client, provider = made
    provider.answer = {**answer(), **odd}
    assert error_of(respond(client))[:2] == (502, "provider_error")


def test_a_streamed_response_passes_each_event_on_and_the_last_carries_the_gateway_part(
    made: tuple[TestClient, Provider],
) -> None:
    client, provider = made
    r = respond(client, stream=True)
    assert r.status_code == 200, r.text
    got = events_of(r)
    assert [e["type"] for e in got] == [json.loads(p.split(b"data: ")[1])["type"] for p in whole_stream()]  # type: ignore[union-attr]
    assert all(e["response"]["model"] == "test-chat" for e in got if "response" in e)
    last = got[-1]["response"]
    assert Decimal(last["gateway"]["cost"]["total_usd"]) == COST and last["usage"]["output_tokens"] == 300
    assert all("gateway" not in e.get("response", {}) for e in got[:-1])
    assert provider.body()["stream"] is True and provider.body()["store"] is False


@pytest.mark.parametrize(
    ("parts", "code"),
    [
        (lambda w: [*w[:5], 1.0, *w[5:]], "timeout"),
        (lambda w: w[:5], "provider_error"),  # cut off before it completed
        (lambda w: [*w[:5], b"data: not JSON\n\n"], "provider_error"),
        (lambda w: [*w[:5], event("error", 5, code="server_error", message=PROMPT)], "provider_error"),
        (lambda w: [*w[:5], event("response.failed", 5, response={**answer(), "status": "failed"})], "provider_error"),
        (lambda w: [*w[:9], event("response.completed", 9, response={**answer(), "usage": None})], "provider_error"),
    ],
)
def test_a_streamed_response_that_goes_wrong_ends_with_an_error_event(
    made: tuple[TestClient, Provider], parts: Callable[[list[bytes | float]], list[bytes | float]], code: str
) -> None:
    client, provider = made
    provider.parts = parts(whole_stream())
    r = respond(client, stream=True)
    got = events_of(r)
    assert got[-1]["type"] == "error" and got[-1]["code"] == code, got[-1]
    assert got[-1]["error"]["gateway"]["request_id"] == r.headers["x-request-id"] and PROMPT not in r.text
    assert got[-1]["sequence_number"] > got[-2]["sequence_number"]


def test_the_request_fields_are_those_of_the_api_file() -> None:
    api = yaml.safe_load((ROOT / "api" / "gateway.openapi.yaml").read_text(encoding="utf-8"))
    schemas = api["components"]["schemas"]
    assert set(ResponseRequest.model_fields) == set(schemas["ResponseRequest"]["properties"])
    assert set(EmbeddingRequest.model_fields) == set(schemas["EmbeddingRequest"]["properties"])


# Embeddings ----------------------------------------------------------------------------------------------------


def test_embeddings_come_back_for_one_text_or_many_with_their_exact_cost(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    r = embed(client)
    assert r.status_code == 200, r.text
    reply = r.json()
    assert reply["object"] == "list" and reply["model"] == "test-embed"
    assert [d["index"] for d in reply["data"]] == [0, 1] and reply["data"][0]["embedding"] == [0.5, -0.25]
    assert reply["usage"] == {"prompt_tokens": 40, "total_tokens": 40}
    assert Decimal(reply["gateway"]["cost"]["total_usd"]) == Decimal(40) * Decimal("0.02") / 10**6
    assert provider.sent[-1].url.path == "/v1/embeddings" and provider.body()["input"] == ["First text", "Second text"]
    one = embed(client, input="Only one text", encoding_format="base64", dimensions=2)
    assert one.status_code == 200 and len(one.json()["data"]) == 1
    assert provider.body()["encoding_format"] == "base64" and provider.body()["dimensions"] == 2


def test_a_fallback_for_embeddings_must_use_the_same_vector_space(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    refused = embed(client, gateway={"fallback": ["other-embed"]})
    assert error_of(refused) == (400, "model_mismatch", "gateway.fallback")
    assert provider.sent == []


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ([], "invalid_request"),
        (["x"] * 2049, "invalid_request"),
        ("x" * (100 * 4 + 8), "context_too_long"),
        ([[1, 2, 3], 5], "invalid_request"),
    ],
)
def test_input_for_embeddings_that_cannot_be_used_is_refused(
    made: tuple[TestClient, Provider], given: Any, code: str
) -> None:
    client, provider = made
    assert error_of(embed(client, input=given))[:2] == (400, code)
    assert provider.sent == []


def test_a_stream_is_not_a_field_of_embeddings(made: tuple[TestClient, Provider]) -> None:
    client, _ = made
    assert error_of(embed(client, stream=True)) == (400, "unsupported_field", "stream")


@pytest.mark.parametrize(
    "odd",
    [
        {"data": [{"object": "embedding", "index": 0, "embedding": [0.5]}]},  # one vector for two texts
        {"data": [{"object": "embedding", "index": 0, "embedding": ["a"]}, {"index": 1, "embedding": [1]}]},
        {"data": "not a list"},
        {"usage": None},
    ],
)
def test_odd_embeddings_of_the_provider_are_a_provider_error(
    made: tuple[TestClient, Provider], odd: dict[str, Any]
) -> None:
    client, provider = made
    provider.vectors = {
        "object": "list",
        "model": "test-embed",
        "data": [{"object": "embedding", "index": i, "embedding": [0.5]} for i in range(2)],
        "usage": {"prompt_tokens": 4, "total_tokens": 4},
        **odd,
    }
    assert error_of(embed(client))[:2] == (502, "provider_error")


# Translation between the two chat formats ----------------------------------------------------------------------

TOOL = {"type": "function", "name": "look_up_order", "description": "Finds an order", "parameters": {"type": "object"}}
SCHEMA = {"type": "json_schema", "name": "order", "schema": {"type": "object"}, "strict": True}
IMAGE = "https://example.org/a.png"


def test_a_response_is_translated_for_a_provider_that_speaks_only_chat(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    conversation = [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": PROMPT},
                {"type": "input_image", "image_url": IMAGE, "detail": "low"},
            ],
        },
        {"type": "function_call", "call_id": "call_1", "name": "look_up_order", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call_1", "output": "Sent on Monday."},
        {"role": "assistant", "content": "Your order was sent."},
        {"type": "message", "role": "user", "content": "Thanks."},
    ]
    provider.chat = chat_answer(tool_calls=[{**CALL, "function": {"name": "look_up_order", "arguments": "{}"}}])
    r = respond(
        client,
        model="chat-only",
        instructions="Answer briefly.",
        input=conversation,
        tools=[TOOL],
        tool_choice={"type": "function", "name": "look_up_order"},
        max_output_tokens=200,
        reasoning={"effort": "high"},
        text={"format": SCHEMA, "verbosity": "low"},
    )
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/v1/chat/completions"
    sent = provider.body()
    call = {"id": "call_1", "type": "function", "function": {"name": "look_up_order", "arguments": "{}"}}
    assert sent["messages"] == [
        {"role": "system", "content": "Answer briefly."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": IMAGE, "detail": "low"}},
            ],
        },
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_1", "content": "Sent on Monday."},
        {"role": "assistant", "content": "Your order was sent."},
        {"role": "user", "content": "Thanks."},
    ]
    assert sent["tools"] == [{"type": "function", "function": {k: v for k, v in TOOL.items() if k != "type"}}]
    assert sent["tool_choice"] == {"type": "function", "function": {"name": "look_up_order"}}
    assert sent["max_completion_tokens"] == 200 and sent["reasoning_effort"] == "high" and sent["verbosity"] == "low"
    assert sent["response_format"] == {
        "type": "json_schema",
        "json_schema": {k: v for k, v in SCHEMA.items() if k != "type"},
    }
    assert sent["store"] is False and not {"input", "instructions", "text", "reasoning", "max_output_tokens"} & set(
        sent
    )
    reply = r.json()
    assert reply["object"] == "response" and reply["model"] == "chat-only" and reply["status"] == "completed"
    assert [o["type"] for o in reply["output"]] == ["message", "function_call"]
    assert reply["output"][0]["content"][0] == {"type": "output_text", "text": "Made-up answer.", "annotations": []}
    assert reply["output"][1] | {"id": ""} == {
        "type": "function_call",
        "id": "",
        "call_id": "call_1",
        "name": "look_up_order",
        "arguments": "{}",
        "status": "completed",
    }
    assert reply["usage"]["input_tokens"] == 1000 and reply["usage"]["output_tokens"] == 300
    assert Decimal(reply["gateway"]["cost"]["total_usd"]) == COST and TO_CHAT in reply["gateway"]["warnings"]


def test_a_chat_request_is_translated_for_a_provider_that_speaks_only_responses(
    made: tuple[TestClient, Provider],
) -> None:
    client, provider = made
    function = {"name": "look_up_order", "description": "Finds an order", "parameters": {"type": "object"}}
    text = [{"type": "output_text", "text": "Made-up", "annotations": []}]
    provider.answer = answer(
        status="incomplete",
        incomplete_details={"reason": "max_output_tokens"},
        output=[{"type": "message", "id": "m", "role": "assistant", "status": "incomplete", "content": text}],
    )
    call = {"id": "call_1", "type": "function", "function": {"name": "look_up_order", "arguments": "{}"}}
    r = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {KEY}"},
        json={
            "model": "responses-only",
            "messages": [
                {"role": "developer", "content": "Answer briefly."},
                {
                    "role": "user",
                    "content": [{"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": IMAGE}}],
                },
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "tool", "tool_call_id": "call_1", "content": [{"type": "text", "text": "Sent on Monday."}]},
            ],
            "tools": [{"type": "function", "function": function}],
            "tool_choice": {"type": "function", "function": {"name": "look_up_order"}},
            "max_tokens": 200,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
        },
    )
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/v1/responses"
    sent = provider.body()
    assert sent["input"] == [
        {"role": "developer", "content": "Answer briefly."},
        {
            "role": "user",
            "content": [{"type": "input_text", "text": PROMPT}, {"type": "input_image", "image_url": IMAGE}],
        },
        {"type": "function_call", "call_id": "call_1", "name": "look_up_order", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call_1", "output": "Sent on Monday."},
    ]
    assert sent["tools"] == [{"type": "function", **function, "strict": False}]  # not strict, as the chat said
    assert sent["tool_choice"] == {"type": "function", "name": "look_up_order"}
    assert sent["max_output_tokens"] == 200 and sent["reasoning"] == {"effort": "low"}
    assert sent["text"] == {"format": {"type": "json_object"}} and sent["store"] is False
    reply = r.json()
    assert reply["object"] == "chat.completion" and reply["model"] == "responses-only"
    assert reply["choices"][0]["message"] == {"role": "assistant", "content": "Made-up"}
    assert reply["choices"][0]["finish_reason"] == "length"
    assert reply["usage"]["prompt_tokens"] == 1000 and reply["usage"]["completion_tokens"] == 300
    assert Decimal(reply["gateway"]["cost"]["total_usd"]) == COST and TO_RESPONSES in reply["gateway"]["warnings"]


def test_a_provider_speaking_the_callers_format_is_chosen_before_one_that_needs_translation(
    made: tuple[TestClient, Provider],
) -> None:
    client, provider = made
    r = respond(client)
    assert provider.sent[-1].url.path == "/v1/responses" and all(
        w["code"] != "format_converted" for w in r.json()["gateway"]["warnings"]
    )


@pytest.mark.parametrize(
    ("asked", "param"),
    [
        ({"n": 2}, "n"),
        ({"stop": ["END"]}, "stop"),
        ({"logprobs": True}, "logprobs"),
        ({"seed": 7}, "seed"),
        ({"presence_penalty": 0.5}, "presence_penalty"),
        (
            {
                "messages": [
                    {"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": "", "format": "wav"}}]}
                ]
            },
            "messages",
        ),
    ],
)
def test_a_chat_request_that_the_responses_format_cannot_say_is_refused(
    made: tuple[TestClient, Provider], asked: dict[str, Any], param: str
) -> None:
    client, provider = made
    body = {"model": "responses-only", "messages": [{"role": "user", "content": PROMPT}], **asked}
    r = client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {KEY}"}, json=body)
    assert error_of(r)[1:] == ("model_mismatch", param)
    assert provider.sent == []


@pytest.mark.parametrize(
    ("asked", "param"),
    [
        ({"include": ["reasoning.encrypted_content"]}, "include"),
        ({"input": [{"type": "reasoning", "id": "rs_1", "summary": []}]}, "input"),
        (
            {"input": [{"role": "user", "content": [{"type": "input_file", "file_url": "https://example.org/a.pdf"}]}]},
            "input",
        ),
        ({"tool_choice": {"type": "allowed_tools", "mode": "auto", "tools": []}}, "tool_choice"),
    ],
)
def test_a_response_that_the_chat_format_cannot_say_is_refused(
    made: tuple[TestClient, Provider], asked: dict[str, Any], param: str
) -> None:
    client, provider = made
    assert error_of(respond(client, model="chat-only", **asked))[1:] == ("model_mismatch", param)
    assert provider.sent == []


def test_a_streamed_response_is_translated_from_a_chat_stream(made: tuple[TestClient, Provider]) -> None:
    client, _ = made
    r = respond(client, model="chat-only", stream=True)
    assert r.status_code == 200, r.text
    got = events_of(r)
    assert [e["sequence_number"] for e in got] == list(range(len(got)))
    assert got[0]["type"] == "response.created" and got[-1]["type"] == "response.completed"
    text = "".join(e["delta"] for e in got if e["type"] == "response.output_text.delta")
    arguments = "".join(e["delta"] for e in got if e["type"] == "response.function_call_arguments.delta")
    assert text == "Made-up answer." and arguments == '{"order": "1001"}'
    final = got[-1]["response"]
    assert [o["type"] for o in final["output"]] == ["message", "function_call"]
    assert final["output"][1]["arguments"] == arguments and final["model"] == "chat-only"
    assert final["usage"]["output_tokens"] == 300 and Decimal(final["gateway"]["cost"]["total_usd"]) == COST


def test_a_chat_stream_is_translated_from_a_responses_stream(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    body = {"model": "responses-only", "messages": [{"role": "user", "content": PROMPT}], "stream": True}
    body["stream_options"] = {"include_usage": True}
    r = client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {KEY}"}, json=body)
    assert r.status_code == 200, r.text
    assert "stream_options" not in provider.body()
    parts = [json.loads(p[6:]) for p in r.text.split("\n\n") if p.startswith("data: {")]
    assert r.text.rstrip().endswith("data: [DONE]")
    assert "".join(c["choices"][0]["delta"].get("content") or "" for c in parts if c["choices"]) == "Made-up answer."
    assert parts[-2]["choices"][0]["finish_reason"] == "stop" and parts[-1]["choices"] == []
    assert parts[-1]["usage"]["completion_tokens"] == 300 and Decimal(parts[-1]["gateway"]["cost"]["total_usd"]) == COST


# Found by the review ------------------------------------------------------------------------------------------


def chat_ask(client: TestClient, **body: Any) -> Any:
    fields = {"model": "responses-only", "messages": [{"role": "user", "content": PROMPT}], **body}
    return client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {KEY}"}, json=fields)


def test_a_translated_answer_that_cannot_be_read_is_the_providers_error_not_ours(
    made: tuple[TestClient, Provider],
) -> None:
    """Our own error is tried again by the libraries, and the provider may already have charged."""
    client, provider = made
    provider.chat = chat_answer(tool_calls=[{"type": "function", "function": {"name": "f", "arguments": "{}"}}])
    assert error_of(respond(client, model="chat-only"))[:2] == (502, "provider_error")
    provider.answer = answer(output=[{"type": "function_call", "name": "f", "arguments": "{}"}])
    assert error_of(chat_ask(client))[:2] == (502, "provider_error")


@pytest.mark.parametrize(
    ("kind", "broken"),
    [
        ("responses", [chunk({"role": "assistant", "content": ""}), chunk({"tool_calls": ["x"]})]),
        ("chat", [event("response.created", 0, response=answer()), event("response.output_text.delta", 1)]),
    ],
)
def test_a_translated_stream_that_cannot_be_read_ends_with_the_providers_error(
    made: tuple[TestClient, Provider], kind: str, broken: list[bytes | float]
) -> None:
    client, provider = made
    provider.chat_parts, provider.parts = broken, broken
    if kind == "responses":
        last = events_of(respond(client, model="chat-only", stream=True))[-1]
        assert last["type"] == "error" and last["code"] == "provider_error"
    else:
        r = chat_ask(client, stream=True)
        last = json.loads([p for p in r.text.split("\n\n") if p.startswith("data: ")][-1][6:])
        assert last["error"]["code"] == "provider_error"


@pytest.mark.parametrize("status", ["failed", "queued", "in_progress", "cancelled"])
def test_a_response_that_did_not_finish_is_the_providers_error_without_its_words(
    made: tuple[TestClient, Provider], status: str
) -> None:
    client, provider = made
    provider.answer = answer(status=status, error={"code": "server_error", "message": "Words of the provider."})
    r = respond(client)
    assert error_of(r)[:2] == (502, "provider_error") and "Words of the provider" not in r.text


def test_a_translated_stream_cut_off_after_the_counts_is_priced_from_the_counts(
    made: tuple[TestClient, Provider], monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_gateway.call import reply

    priced: list[Any] = []
    original = reply.Replier._price

    def price(self: reply.Replier, call: Any, usage: Any) -> None:
        priced.append(usage)
        original(self, call, usage)

    monkeypatch.setattr(reply.Replier, "_price", price)
    client, provider = made
    provider.chat_parts = CHAT_STREAM[:-1]  # the counts came, then the connection dropped before [DONE]
    assert events_of(respond(client, model="chat-only", stream=True))[-1]["type"] == "error"
    assert [(u.input_tokens, u.output_tokens, u.estimated) for u in priced] == [(1000, 300, False)]


def test_a_refusal_in_a_chat_stream_reaches_a_caller_of_the_responses_format(
    made: tuple[TestClient, Provider],
) -> None:
    client, provider = made
    provider.chat_parts = [
        chunk({"role": "assistant", "content": ""}),
        chunk({"refusal": "I cannot help"}),
        chunk({"refusal": " with that."}),
        chunk({}, "stop"),
        chunk(None, usage={"prompt_tokens": 1000, "completion_tokens": 300, "total_tokens": 1300}),
        b"data: [DONE]\n\n",
    ]
    got = events_of(respond(client, model="chat-only", stream=True))
    assert "".join(e["delta"] for e in got if e["type"] == "response.refusal.delta") == "I cannot help with that."
    content = got[-1]["response"]["output"][0]["content"]
    assert content == [{"type": "refusal", "refusal": "I cannot help with that."}]
    assert [e["sequence_number"] for e in got] == list(range(len(got)))


def test_a_tool_keeps_its_strictness_across_the_two_formats(made: tuple[TestClient, Provider]) -> None:
    """A chat tool is not strict unless it says so; a Responses tool is strict unless it says not."""
    client, provider = made
    function = {"name": "f", "parameters": {"type": "object"}}
    assert chat_ask(client, tools=[{"type": "function", "function": function}]).status_code == 200
    assert provider.body()["tools"] == [{"type": "function", **function, "strict": False}]
    r = respond(client, model="chat-only", tools=[{"type": "function", **function}])
    assert provider.body()["tools"] == [{"type": "function", "function": function}]
    assert {"code": "value_replaced", "field": "tools.strict", "asked_for": None, "used": "false"} in r.json()[
        "gateway"
    ]["warnings"]
    respond(client, model="chat-only", tools=[{"type": "function", **function, "strict": True}])
    assert provider.body()["tools"] == [{"type": "function", "function": {**function, "strict": True}}]


def test_the_older_name_of_the_output_limit_is_kept_when_the_newer_is_null(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    assert chat_ask(client, max_completion_tokens=None, max_tokens=50).status_code == 200
    assert provider.body()["max_output_tokens"] == 50


def test_what_translation_leaves_out_is_named_in_a_warning(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    messages = [
        {"role": "user", "name": "made-up-person", "content": PROMPT},
        {"role": "assistant", "content": None, "refusal": "No."},
        {"role": "user", "content": "Please."},
    ]
    r = chat_ask(
        client, messages=messages, stream=True, stream_options={"include_usage": True, "include_obfuscation": False}
    )
    warned = [
        w["field"]
        for w in r.text
        and json.loads([p for p in r.text.split("\n\n") if '"gateway"' in p][-1][6:])["gateway"]["warnings"]
        if w["code"] == "value_removed"
    ]
    assert {"messages.name", "messages.refusal", "stream_options.include_obfuscation"} <= set(warned)
    assert all("name" not in i and "refusal" not in i for i in provider.body()["input"])


def test_a_function_call_cut_short_by_the_limit_is_not_shown_as_complete(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    cut = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_1",
        "name": "f",
        "arguments": '{"or',
        "status": "incomplete",
    }
    provider.answer = answer(status="incomplete", incomplete_details={"reason": "max_output_tokens"}, output=[cut])
    assert chat_ask(client).json()["choices"][0]["finish_reason"] == "length"


@pytest.mark.parametrize(
    ("asked", "vector"),
    [
        ({}, []),  # empty
        ({}, "AAAA"),  # base64, when numbers were asked for
        ({"encoding_format": "base64"}, [0.5, 0.25]),  # numbers, when base64 was asked for
        ({"dimensions": 3}, [0.5, 0.25]),  # not the size asked for
    ],
)
def test_vectors_not_as_asked_are_the_providers_error(
    made: tuple[TestClient, Provider], asked: dict[str, Any], vector: Any
) -> None:
    client, provider = made
    provider.vectors = {
        "object": "list",
        "model": "test-embed",
        "data": [{"object": "embedding", "index": i, "embedding": vector} for i in range(2)],
        "usage": {"prompt_tokens": 4, "total_tokens": 4},
    }
    assert error_of(embed(client, **asked))[:2] == (502, "provider_error")


def test_one_list_of_tokens_is_one_input_for_embeddings(made: tuple[TestClient, Provider]) -> None:
    client, provider = made
    r = embed(client, input=[101, 2023, 102])
    assert r.status_code == 200, r.text
    assert len(r.json()["data"]) == 1 and provider.body()["input"] == [101, 2023, 102]


# The official library, against the real test model -------------------------------------------------------------


@pytest.fixture
def real(tmp_path: Path, test_model: TestModelServer) -> Iterator[openai.OpenAI]:
    port = _free_port()
    s = snapshot(f"127.0.0.1:{test_model.port}")
    s["prices"] += [price(EMBED, "0.02", "0.00")]
    one_format(s)
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings(tmp_path, {ORG: s})), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    started = time.monotonic()
    while not server.started:
        assert time.monotonic() - started < 10
        time.sleep(0.05)
    yield openai.OpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key=KEY, max_retries=0)
    server.should_exit = True
    thread.join(10)


def test_the_official_library_gets_a_response_and_its_exact_cost(real: openai.OpenAI) -> None:
    r = real.responses.create(model="test-small", input="Hello, test model.", max_output_tokens=40)
    assert r.output_text and r.to_dict()["store"] is False and r.usage is not None
    gateway: dict[str, Any] = r.to_dict()["gateway"]  # type: ignore[assignment]
    expected = (
        Decimal(r.usage.input_tokens) * Decimal("0.10") + Decimal(r.usage.output_tokens) * Decimal("0.40")
    ) / 10**6
    assert Decimal(gateway["cost"]["total_usd"]) == expected


def test_the_official_library_checks_every_event_of_a_streamed_response(real: openai.OpenAI) -> None:
    with real.responses.stream(model="test-chat", input="Hello, test model.") as stream:
        kinds = [e.type for e in stream]
        final = stream.get_final_response()
    assert kinds[0] == "response.created" and kinds[-1] == "response.completed"
    assert "response.output_text.delta" in kinds and final.output_text
    assert final.to_dict()["gateway"]["cost"]["is_complete"] is True  # type: ignore[index]


@pytest.mark.parametrize("name", ["test-chat", "chat-only", "responses-only"])
def test_the_official_library_checks_every_event_of_a_translated_stream(real: openai.OpenAI, name: str) -> None:
    with real.responses.stream(model=name, input="Hello, test model.") as stream:
        final = stream.get_final_response()
    chunks = list(
        real.chat.completions.create(
            model=name,
            messages=[{"role": "user", "content": "Hello, test model."}],
            stream=True,
            stream_options={"include_usage": True},
        )
    )
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    assert final.output_text == text and chunks[-1].usage is not None


CONVERSATION: list[dict[str, Any]] = [
    {"role": "user", "content": "Where is order 1001?"},
    {"role": "assistant", "content": "Which shop was it from?"},
    {"role": "user", "content": "The Dubai shop."},
]


def test_the_same_conversation_in_both_formats_gives_equal_token_counts_and_cost(real: openai.OpenAI) -> None:
    """Asked as a chat and as a response, of a provider that speaks the format and of one that needs translation."""
    found = set()
    for name in ("test-chat", "chat-only", "responses-only"):
        system: list[Any] = [{"role": "system", "content": "Answer briefly."}]
        chat = real.chat.completions.create(model=name, messages=system + CONVERSATION)
        response = real.responses.create(model=name, instructions="Answer briefly.", input=CONVERSATION)  # type: ignore[arg-type]
        assert chat.usage is not None and response.usage is not None
        for counts, reply in (
            ((chat.usage.prompt_tokens, chat.usage.completion_tokens), chat.to_dict()),
            ((response.usage.input_tokens, response.usage.output_tokens), response.to_dict()),
        ):
            found.add((counts, Decimal(reply["gateway"]["cost"]["total_usd"])))  # type: ignore[index]
        assert chat.choices[0].message.content == response.output_text
    assert len(found) == 1, found


def test_the_official_library_gets_embeddings(real: openai.OpenAI) -> None:
    r = real.embeddings.create(model="test-embed", input=["First text", "Second text"])
    assert len(r.data) == 2 and len(r.data[0].embedding) == 8 and r.usage.prompt_tokens > 0


def test_the_api_check_passes_against_the_real_gateway(real: openai.OpenAI) -> None:
    """api/tests/check_api.py, whose stand-in only replays the API file's examples, here asks the real Gateway."""
    done = subprocess.run(  # noqa: S603  # this repository's own check, with this Python
        [sys.executable, str(ROOT / "api" / "tests" / "check_api.py")],
        env={**os.environ, "GATEWAY_URL": str(real.base_url), "GATEWAY_KEY": KEY},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    assert "FAIL" not in done.stdout and f"Asking the Gateway at {real.base_url}" in done.stdout
    last = done.stdout.strip().splitlines()[-1].split()
    assert last[0] == last[2] and int(last[0]) >= 15, last  # 3 of the files and 12 of the operations
