"""Step 1.21, part 1: Claude from Anthropic, through the Messages format, tested with recorded answers.

A caller speaks OpenAI's chat format or the Responses format. The adapter translates the request, the answer, a
stream, the token counts, the finish reasons and the errors, following docs/architecture/providers.md: same meaning
or a clear refusal. Anthropic leaves cached input out of its input count, so it is added back. The recorded answers
have the shape of Anthropic's own examples (recorded/README.md), so no account or key is needed.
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
    ORG,
    OTHER_PROJECT,
    PROJECT,
    PROMPT,
    a_key,
    account,
    deployment,
    error_of,
    key_row,
    model,
    price,
    settings,
    snapshot,
)
from pydantic import SecretStr
from test_chat import SHORT, Streamer, ended_with, events

from llm_gateway.app import create_app
from llm_shared.secret_store import open_store

RECORDED = Path(__file__).parent / "recorded"
MESSAGE = json.loads((RECORDED / "anthropic-message-2027-01-02.json").read_text(encoding="utf-8"))
STREAM = (RECORDED / "anthropic-stream-2027-01-02.txt").read_bytes()
CLAUDE, CLAUDE_ACCOUNT = uuid.uuid4(), uuid.uuid4()
KEY, OTHER_KEY = a_key("us"), a_key("us")  # Anthropic is approved in the US only
SECRET = "-".join(("sk", "ant", "made", "up", "secret", "5678"))  # made up, in pieces so no scanner takes it
# Claude Opus 5.6 at Anthropic's prices: $4 in, $0.20 read from the cache, $5 written to it, $20 out, per million.
PRICES = {"cached_input_token": "0.20", "cache_write_token": "5.00"}
COST = (Decimal(1000) * 4 + Decimal(200) * Decimal("0.20") + Decimal(100) * 5 + Decimal(300) * 20) / 10**6
IMAGE = "data:image/png;base64," + (  # one white dot
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg=="
)
TOOL = {
    "type": "function",
    "function": {
        "name": "get_rate",
        "description": "The made-up exchange rate of a currency.",
        "parameters": {"type": "object", "properties": {"currency": {"type": "string"}}, "required": ["currency"]},
    },
}

FLAT_TOOL = {"type": "function", **TOOL["function"]}  # type: ignore[dict-item]  # the Responses format's shape


def claude_snapshot() -> dict[str, Any]:
    snap = snapshot("x", api_keys=[key_row(KEY), key_row(OTHER_KEY, OTHER_PROJECT)])
    claude = model(
        CLAUDE,
        "claude-chat",
        provider="anthropic",
        supports_tools=True,
        input_media=["text", "image", "file"],
        reasoning_levels=["low", "medium", "high", "xhigh", "max"],
        max_output_tokens=128000,
        context_tokens=1000000,
    )
    snap["models"].append(claude)
    snap["accounts"].append(
        account(
            "api.anthropic.com",
            CLAUDE_ACCOUNT,
            connection_type="anthropic",
            sign_in_method="api_key",
            is_self_hosted=False,
            plain_http=False,
            vault_ref="set below",
        )
    )
    snap["deployments"].append(
        deployment(
            CLAUDE,
            "claude-opus-5-6",
            CLAUDE_ACCOUNT,
            accepts_formats=["messages"],
            processing_location="anthropic-us",
        )
    )
    snap["project_models"] += [
        {"project_id": str(p), "model_id": str(CLAUDE), "expires_at": None} for p in (PROJECT, OTHER_PROJECT)
    ]
    snap["prices"].append(price(CLAUDE, "4.00", "20.00", more=PRICES))
    return snap


class Anthropic(Streamer):
    """A made-up Anthropic: the recorded answer, or the recorded stream, unless told otherwise."""

    def __init__(self) -> None:
        super().__init__()
        self.answer = MESSAGE
        self.parts = [STREAM]


async def public(host: str, port: int) -> list[str]:
    return ["160.79.104.10"] if host == "api.anthropic.com" else []  # a public address; nothing connects to it


@pytest.fixture
def claude(tmp_path: Path) -> Iterator[tuple[TestClient, Anthropic]]:
    provider = Anthropic()
    plain = settings(tmp_path, {}, region="us")
    ref = open_store(plain, writable=True).put("provider-account-made-up", SecretStr(SECRET))
    snap = claude_snapshot()
    next(a for a in snap["accounts"] if a["id"] == str(CLAUDE_ACCOUNT))["vault_ref"] = str(ref)
    app = create_app(
        settings(tmp_path, {ORG: snap}, region="us"),
        provider_transport=httpx.MockTransport(provider),
        look_up=public,
        limits=SHORT,
    )
    with TestClient(app) as client:
        yield client, provider


def chat(client: TestClient, key: str = KEY, **body: Any) -> Any:
    fields = {"model": "claude-chat", "messages": [{"role": "user", "content": PROMPT}], **body}
    return client.post("/v1/chat/completions", json=fields, headers={"Authorization": f"Bearer {key}"})


def warnings_of(r: Any) -> set[tuple[str, str | None]]:
    return {(w["code"], w["field"]) for w in r.json()["gateway"]["warnings"]}


# What is sent --------------------------------------------------------------------------------------------------


def test_the_key_goes_in_anthropics_own_header_with_the_api_version_and_us_processing(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, provider = claude
    r = chat(client)
    assert r.status_code == 200, r.text
    sent = provider.sent[-1]
    assert sent.url.scheme == "https" and sent.url.path == "/v1/messages"
    assert sent.extensions["sni_hostname"] == "api.anthropic.com"
    assert sent.headers["x-api-key"] == SECRET and "authorization" not in sent.headers
    assert sent.headers["anthropic-version"] == "2026-10-21"
    body = provider.body()
    assert body["model"] == "claude-opus-5-6" and body["inference_geo"] == "us"
    assert body["max_tokens"] == 8000  # the project's standard limit: Anthropic needs one
    assert ("format_converted", "model") in warnings_of(r)
    assert SECRET not in r.text


def test_a_whole_conversation_with_an_image_a_tool_and_its_result_is_translated(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, provider = claude
    messages = [
        {"role": "system", "content": "Answer in one line."},
        {"role": "developer", "content": [{"type": "text", "text": "Use the tool for rates."}]},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What does this made-up invoice cost in dirhams?"},
                {"type": "image_url", "image_url": {"url": IMAGE}},
                {"type": "image_url", "image_url": {"url": "https://files.example.com/invoice.png"}},
            ],
        },
        {
            "role": "assistant",
            "content": "Let me look up the rate.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "get_rate", "arguments": '{"currency": "AED"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "3.67"},
    ]
    r = chat(
        client,
        messages=messages,
        tools=[TOOL],
        tool_choice="required",
        parallel_tool_calls=False,
        stop=["END"],
        max_completion_tokens=500,
        reasoning_effort="high",
    )
    assert r.status_code == 200, r.text
    body = provider.body()
    assert body["system"] == [
        {"type": "text", "text": "Answer in one line."},
        {"type": "text", "text": "Use the tool for rates."},
    ]
    assert body["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What does this made-up invoice cost in dirhams?"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": IMAGE.split(",")[1]}},
                {"type": "image", "source": {"type": "url", "url": "https://files.example.com/invoice.png"}},
            ],
        },
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Let me look up the rate."},
                {"type": "tool_use", "id": "call_1", "name": "get_rate", "input": {"currency": "AED"}},
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "3.67"}]},
    ]
    assert body["tools"] == [
        {
            "name": "get_rate",
            "description": "The made-up exchange rate of a currency.",
            "input_schema": TOOL["function"]["parameters"],  # type: ignore[index]
        }
    ]
    assert body["tool_choice"] == {"type": "any", "disable_parallel_tool_use": True}
    assert body["stop_sequences"] == ["END"] and body["max_tokens"] == 500
    assert body["thinking"] == {"type": "adaptive"} and body["output_config"] == {"effort": "high"}
    assert "stream" not in body and "temperature" not in body


def test_a_pdf_goes_as_a_document(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    pdf = {"type": "file", "file": {"filename": "invoice.pdf", "file_data": "data:application/pdf;base64,JVBERi0x"}}
    r = chat(client, messages=[{"role": "user", "content": [{"type": "text", "text": "Read it."}, pdf]}])
    assert r.status_code == 200, r.text
    assert provider.body()["messages"][0]["content"][1] == {
        "type": "document",
        "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0x"},
    }


@pytest.mark.parametrize(
    ("asked", "sent"),
    [
        ("auto", {"type": "auto"}),
        ("none", {"type": "none"}),
        ({"type": "function", "function": {"name": "get_rate"}}, {"type": "tool", "name": "get_rate"}),
    ],
)
def test_each_tool_choice_has_its_match(claude: tuple[TestClient, Anthropic], asked: Any, sent: Any) -> None:
    client, provider = claude
    assert chat(client, tools=[TOOL], tool_choice=asked).status_code == 200
    assert provider.body()["tool_choice"] == sent


def test_a_json_schema_answer_is_asked_for_in_anthropics_way(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    schema = {"type": "object", "properties": {"total": {"type": "number"}}, "required": ["total"]}
    fmt = {"type": "json_schema", "json_schema": {"name": "invoice", "schema": schema, "strict": True}}
    assert chat(client, response_format=fmt).status_code == 200
    assert provider.body()["output_config"] == {"format": {"type": "json_schema", "schema": schema}}


# What Anthropic cannot do --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("field", "value"), [("temperature", 0.2), ("top_p", 0.9), ("seed", 7)])
def test_settings_anthropic_refuses_are_removed_with_a_warning_or_refused(
    claude: tuple[TestClient, Anthropic], field: str, value: Any
) -> None:
    """The newest API version refuses temperature and top_p on every model, and Anthropic has no seed."""
    client, provider = claude
    r = chat(client, **{field: value})
    assert r.status_code == 200, r.text
    assert field not in provider.body() and ("value_removed", field) in warnings_of(r)
    count = len(provider.sent)
    assert error_of(chat(client, OTHER_KEY, **{field: value})) == (400, "model_mismatch", field)
    assert len(provider.sent) == count  # refused before it was sent


@pytest.mark.parametrize(
    ("field", "value"),
    [("n", 2), ("logprobs", True), ("response_format", {"type": "json_object"})],
)
def test_what_would_change_the_answer_is_always_refused(
    claude: tuple[TestClient, Anthropic], field: str, value: Any
) -> None:
    client, provider = claude
    for key in (KEY, OTHER_KEY):
        assert error_of(chat(client, key, **{field: value})) == (400, "model_mismatch", field)
    assert provider.sent == []


def test_a_tool_call_with_arguments_that_are_not_json_is_refused(claude: tuple[TestClient, Anthropic]) -> None:
    client, _ = claude
    call = {"id": "call_1", "type": "function", "function": {"name": "get_rate", "arguments": "{not json"}}
    messages = [
        {"role": "user", "content": PROMPT},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_1", "content": "3.67"},
    ]
    status, code, _ = error_of(chat(client, messages=messages, tools=[TOOL]))
    assert (status, code) == (400, "invalid_request")


@pytest.mark.parametrize(
    ("path", "tool"),
    [
        ("/v1/chat/completions", {"type": "function"}),
        ("/v1/chat/completions", {"type": "function", "function": {"description": "No name."}}),
        ("/v1/responses", {"type": "function", "function": {"name": "get_rate"}}),  # the chat shape
    ],
)
def test_a_tool_without_a_name_is_refused_as_the_provider_would(
    claude: tuple[TestClient, Anthropic], path: str, tool: dict[str, Any]
) -> None:
    client, provider = claude
    fields = {"messages": [{"role": "user", "content": PROMPT}]} if "chat" in path else {"input": PROMPT}
    r = client.post(
        path, json={"model": "claude-chat", **fields, "tools": [tool]}, headers={"Authorization": f"Bearer {KEY}"}
    )
    assert error_of(r)[:2] == (400, "invalid_request")
    assert provider.sent == []


# What comes back -----------------------------------------------------------------------------------------------


def test_the_answer_comes_back_in_chat_format_with_cached_input_added_back(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, _ = claude
    r = chat(client, tools=[TOOL])
    assert r.status_code == 200, r.text
    choice = r.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["content"] == "The invoice shows a made-up total."
    assert choice["message"]["tool_calls"] == [
        {
            "id": "toolu_01MadeUpTool00000000001",
            "type": "function",
            "function": {"name": "get_rate", "arguments": '{"currency": "AED"}'},
        }
    ]
    # Anthropic counts 1,000 new tokens, 200 read from its cache and 100 written to it: 1,300 in all.
    assert r.json()["usage"] == {
        "prompt_tokens": 1300,
        "completion_tokens": 300,
        "total_tokens": 1600,
        "prompt_tokens_details": {"cached_tokens": 200},
        "completion_tokens_details": {"reasoning_tokens": 120},
    }
    assert r.json()["model"] == "claude-chat"


def test_the_cost_is_the_providers_own_figure(claude: tuple[TestClient, Anthropic]) -> None:
    client, _ = claude
    cost = chat(client).json()["gateway"]["cost"]
    assert cost["is_complete"] is True and Decimal(cost["total_usd"]) == COST


@pytest.mark.parametrize(
    ("reason", "finish"),
    [
        ("end_turn", "stop"),
        ("stop_sequence", "stop"),
        ("max_tokens", "length"),
        ("model_context_window_exceeded", "length"),
        ("tool_use", "tool_calls"),
        ("refusal", "content_filter"),
    ],
)
def test_each_finish_reason_keeps_its_meaning(claude: tuple[TestClient, Anthropic], reason: str, finish: str) -> None:
    client, provider = claude
    provider.answer = {**MESSAGE, "stop_reason": reason}
    r = chat(client)
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["finish_reason"] == finish


@pytest.mark.parametrize("reason", ["schema_enforcement_failed", "pause_turn", "a_new_reason"])
def test_an_answer_that_cannot_be_used_as_it_is_is_the_providers_error(
    claude: tuple[TestClient, Anthropic], reason: str
) -> None:
    """A schema that was not kept must be thrown away; a paused turn would need another call; an unknown reason
    has no known meaning. None of them is passed on as if it were a finished answer."""
    client, provider = claude
    provider.answer = {**MESSAGE, "stop_reason": reason}
    assert error_of(chat(client))[:2] == (502, "provider_error")


@pytest.mark.parametrize(
    "broken",
    [
        {**MESSAGE, "usage": {"output_tokens": 3}},
        {**MESSAGE, "usage": {**MESSAGE["usage"], "input_tokens": -1}},
        {**MESSAGE, "content": "words"},
        {**MESSAGE, "content": [{"type": "tool_use", "id": "toolu_1", "name": "get_rate", "input": "AED"}]},
        [],
    ],
)
def test_an_answer_of_another_shape_is_the_providers_error(claude: tuple[TestClient, Anthropic], broken: Any) -> None:
    client, provider = claude
    provider.answer = broken
    status, code, _ = error_of(chat(client))
    assert (status, code) == (502, "provider_error")


@pytest.mark.parametrize(
    ("status", "shown", "code"),
    [
        (400, 400, "invalid_request"),
        (401, 502, "provider_error"),
        (404, 404, "model_retired"),
        (429, 429, "provider_busy"),
        (529, 429, "provider_busy"),  # Anthropic is overloaded
        (500, 502, "provider_error"),
    ],
)
def test_each_refusal_of_anthropic_becomes_one_of_our_codes(
    claude: tuple[TestClient, Anthropic], status: int, shown: int, code: str
) -> None:
    client, provider = claude
    provider.status, provider.headers = status, {"retry-after": "7"}
    provider.answer = {"type": "error", "error": {"type": "made_up_error", "message": PROMPT}, "request_id": "req_1"}
    r = chat(client)
    assert error_of(r)[:2] == (shown, code)
    assert PROMPT not in r.text  # the provider's words can repeat the prompt
    if code == "provider_busy":
        assert r.headers["retry-after"] == "7"


def test_a_responses_request_reaches_claude_too(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    r = client.post(
        "/v1/responses",
        json={"model": "claude-chat", "input": PROMPT, "instructions": "Be brief.", "tools": [FLAT_TOOL]},
        headers={"Authorization": f"Bearer {KEY}"},
    )
    assert r.status_code == 200, r.text
    assert provider.sent[-1].url.path == "/v1/messages"
    assert provider.body()["system"] == [{"type": "text", "text": "Be brief."}]
    got = r.json()
    assert got["object"] == "response" and got["usage"]["input_tokens"] == 1300
    assert got["usage"]["input_tokens_details"]["cached_tokens"] == 200
    assert [o["type"] for o in got["output"]] == ["message", "function_call"]


# A streamed answer ---------------------------------------------------------------------------------------------


def test_a_stream_comes_back_as_chat_parts_with_the_same_counts_and_cost(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    r = chat(client, stream=True, stream_options={"include_usage": True}, tools=[TOOL])
    assert r.status_code == 200, r.text
    assert provider.body()["stream"] is True
    got = events(r)
    assert got[-1] == "[DONE]"
    parts = [p for p in got if p != "[DONE]"]
    text = "".join(c["delta"].get("content") or "" for p in parts for c in p["choices"])
    assert text == "The invoice shows a made-up total."
    calls = [t for p in parts for c in p["choices"] for t in c["delta"].get("tool_calls") or []]
    assert calls[0]["id"] == "toolu_01MadeUpTool00000000001" and calls[0]["function"]["name"] == "get_rate"
    assert "".join(t["function"].get("arguments") or "" for t in calls) == '{"currency": "AED"}'
    assert [c["finish_reason"] for p in parts for c in p["choices"] if c["finish_reason"]] == ["tool_calls"]
    assert parts[-1]["usage"]["prompt_tokens"] == 1300 and parts[-1]["usage"]["completion_tokens"] == 300
    assert parts[-1]["usage"]["prompt_tokens_details"] == {"cached_tokens": 200}
    assert Decimal(parts[-1]["gateway"]["cost"]["total_usd"]) == COST
    assert all(p["model"] == "claude-chat" for p in parts)


def test_a_stream_that_breaks_before_its_end_ends_with_the_providers_error(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, provider = claude
    provider.parts = [STREAM.split(b"event: message_delta")[0]]
    assert ended_with(chat(client, stream=True)) == "provider_error"


def test_an_error_in_the_middle_of_a_stream_ends_it(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    start = STREAM.split(b"event: content_block_stop")[0]
    overloaded = (
        b'event: error\ndata: {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}\n\n'
    )
    provider.parts = [start, overloaded]
    r = chat(client, stream=True)
    assert r.status_code == 200
    last = events(r)[-1]
    assert last["error"]["code"] == "provider_busy" and "Overloaded" not in r.text


def test_a_stream_that_falls_silent_ends_with_timeout(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    provider.parts = [STREAM.split(b"event: message_delta")[0], 1.5]
    assert ended_with(chat(client, stream=True)) == "timeout"


def test_a_model_that_does_not_start_in_time_is_a_timeout(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    provider.wait = 2.0
    assert error_of(chat(client))[:2] == (504, "timeout")


def test_a_stream_to_a_responses_caller_is_translated_as_well(claude: tuple[TestClient, Anthropic]) -> None:
    client, _ = claude
    r = client.post(
        "/v1/responses",
        json={"model": "claude-chat", "input": PROMPT, "stream": True},
        headers={"Authorization": f"Bearer {KEY}"},
    )
    assert r.status_code == 200, r.text
    names = [line.removeprefix("event: ") for line in r.text.splitlines() if line.startswith("event: ")]
    assert names[0] == "response.created" and names[-1] == "response.completed"
    last = json.loads(r.text.strip().split("\n")[-1].removeprefix("data: "))
    assert last["response"]["usage"]["input_tokens"] == 1300


# Found by the review ------------------------------------------------------------------------------------------


def test_a_count_left_empty_at_the_end_of_a_stream_keeps_the_one_from_its_start(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, provider = claude
    end = b'{"input_tokens": null, "cache_creation_input_tokens": null, "cache_read_input_tokens": null, '
    provider.parts = [
        STREAM.replace(
            b'{"input_tokens": 1000, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 200, '
            b'"output_tokens": 300',
            end + b'"output_tokens": 300',
        )
    ]
    assert end in provider.parts[0]  # type: ignore[operator]
    parts = [p for p in events(chat(client, stream=True, stream_options={"include_usage": True})) if p != "[DONE]"]
    assert parts[-1]["usage"]["prompt_tokens"] == 1300
    assert Decimal(parts[-1]["gateway"]["cost"]["total_usd"]) == COST


def test_a_streamed_tool_call_without_arguments_has_an_empty_object_as_without_streaming(
    claude: tuple[TestClient, Anthropic],
) -> None:
    client, provider = claude
    provider.parts = [
        STREAM.replace(b'"partial_json": "{\\"currency\\": \\"A"', b'"partial_json": ""').replace(
            b'"partial_json": "ED\\"}"', b'"partial_json": ""'
        )
    ]
    assert b"currency" not in provider.parts[0].split(b"tool_use")[-1]  # type: ignore[union-attr]
    parts = [p for p in events(chat(client, stream=True, tools=[TOOL])) if p != "[DONE]"]
    calls = [t for p in parts for c in p["choices"] for t in c["delta"].get("tool_calls") or []]
    assert "".join(t["function"].get("arguments") or "" for t in calls) == "{}"


@pytest.mark.parametrize(
    "messages",
    [
        [
            {"role": "user", "content": PROMPT},
            {"role": "assistant", "content": "Made-up answer."},
            {"role": "system", "content": "Now be brief."},
            {"role": "user", "content": "And again?"},
        ],
        [{"role": "user", "content": PROMPT}, {"role": "assistant", "content": ""}, {"role": "user", "content": "?"}],
    ],
)
def test_a_conversation_claude_would_refuse_is_refused_before_it_is_sent_naming_the_message(
    claude: tuple[TestClient, Anthropic], messages: list[dict[str, Any]]
) -> None:
    client, provider = claude
    status, code, param = error_of(chat(client, messages=messages))
    assert (status, code) == (400, "model_mismatch") and param is not None and param.startswith("messages[")
    assert provider.sent == []


def test_a_speakers_name_and_a_refusal_are_left_out_with_a_warning(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    messages = [
        {"role": "user", "content": PROMPT, "name": "made_up_person"},
        {"role": "assistant", "content": "Made-up answer.", "refusal": None},
        {"role": "assistant", "content": "More.", "refusal": "I cannot."},
        {"role": "user", "content": "Go on."},
    ]
    r = chat(client, messages=messages)
    assert r.status_code == 200, r.text
    assert {("value_removed", "messages[0].name"), ("value_removed", "messages[2].refusal")} <= warnings_of(r)
    assert "made_up_person" not in json.dumps(provider.body())


@pytest.mark.parametrize(
    "end",
    [
        b'"usage": {"output_tokens": null}}',
        b'"usage": {}}',
        b'"usage": null}',
    ],
)
def test_a_stream_whose_end_gives_no_output_count_is_the_providers_error(
    claude: tuple[TestClient, Anthropic], end: bytes
) -> None:
    """The count at the start is a placeholder, so the answer could not be priced exactly."""
    client, provider = claude
    head, _, tail = STREAM.partition(b'"stop_sequence": null}, ')
    provider.parts = [head + b'"stop_sequence": null}, ' + end + tail[tail.index(b"\n") :]]
    assert ended_with(chat(client, stream=True)) == "provider_error"


def test_an_earlier_answer_that_was_only_a_refusal_keeps_its_words(claude: tuple[TestClient, Anthropic]) -> None:
    client, provider = claude
    messages = [
        {"role": "user", "content": PROMPT},
        {"role": "assistant", "content": None, "refusal": "I cannot help with that."},
        {"role": "user", "content": "Then summarise it in one line."},
    ]
    r = chat(client, messages=messages)
    assert r.status_code == 200, r.text
    assert provider.body()["messages"][1] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "I cannot help with that."}],
    }
    assert ("value_replaced", "messages[1].refusal") in warnings_of(r)
