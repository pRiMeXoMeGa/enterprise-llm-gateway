"""The test model answers in OpenAI's formats, checked with the official OpenAI library, and fails on request."""

import socket
import threading
import time
from collections.abc import Iterator

import httpx
import openai
import pytest
import uvicorn
from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionChunk, ChatCompletionMessageParam

from llm_shared.settings import SettingsError, load
from llm_test_model.app import create_app
from llm_test_model.settings import TestModelSettings

HELLO: list[ChatCompletionMessageParam] = [{"role": "user", "content": "Hello, who are you?"}]


@pytest.fixture
def client() -> Iterator[openai.OpenAI]:
    settings = load(TestModelSettings, {"SLOW_SECONDS": "0.2"})
    with TestClient(create_app(settings)) as http:
        yield openai.OpenAI(base_url="http://testserver/v1", api_key="not-checked", http_client=http, max_retries=0)


def test_a_chat_answer_has_text_token_counts_and_a_finish_reason(client: openai.OpenAI) -> None:
    r = client.chat.completions.create(model="test-chat", messages=HELLO)
    assert "made-up" in (r.choices[0].message.content or "")
    assert r.choices[0].finish_reason == "stop"
    assert r.usage and r.usage.prompt_tokens > 0 and r.usage.completion_tokens > 0
    assert r.usage.total_tokens == r.usage.prompt_tokens + r.usage.completion_tokens


def test_the_same_message_always_gets_the_same_answer(client: openai.OpenAI) -> None:
    first = client.chat.completions.create(model="test-chat", messages=HELLO)
    second = client.chat.completions.create(model="test-chat", messages=HELLO)
    assert first.choices[0].message.content == second.choices[0].message.content


def test_a_chat_answer_streams_in_parts_with_usage_at_the_end(client: openai.OpenAI) -> None:
    chunks = list(
        client.chat.completions.create(
            model="test-chat",
            messages=HELLO,
            stream=True,
            stream_options={"include_usage": True},
        )
    )
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    assert len([c for c in chunks if c.choices and c.choices[0].delta.content]) > 2
    assert "made-up" in text
    assert chunks[-1].usage and chunks[-1].usage.completion_tokens > 0 and not chunks[-1].choices


def test_the_responses_format_works_normal_and_streaming(client: openai.OpenAI) -> None:
    r = client.responses.create(model="test-chat", input="Hello", store=False)
    assert "made-up" in r.output_text and r.usage and r.usage.output_tokens > 0
    events = list(client.responses.create(model="test-chat", input="Hello", stream=True))
    assert events[0].type == "response.created" and events[-1].type == "response.completed"
    assert "".join(e.delta for e in events if e.type == "response.output_text.delta") == r.output_text
    with client.responses.stream(model="test-chat", input="Hello") as stream:  # checks each event's place
        kinds = [e.type for e in stream]
        assert stream.get_final_response().output_text == r.output_text
    assert [e.type for e in events] == kinds and [e.sequence_number for e in events] == list(range(len(events)))
    limited = list(client.responses.create(model="test-chat", input="Hello", stream=True, max_output_tokens=1))
    assert limited[-1].type == "response.incomplete"


def test_embeddings_are_repeatable_and_have_the_asked_size(client: openai.OpenAI) -> None:
    a = client.embeddings.create(model="test-embed", input=["First text", "Second text"], dimensions=16)
    b = client.embeddings.create(model="test-embed", input=["First text"], dimensions=16)
    assert len(a.data) == 2 and len(a.data[0].embedding) == 16
    assert a.data[0].embedding == pytest.approx(b.data[0].embedding)
    assert a.data[0].embedding != a.data[1].embedding
    assert a.usage.prompt_tokens > 0


def test_the_model_list_names_every_test_model(client: openai.OpenAI) -> None:
    names = {m.id for m in client.models.list()}
    assert {
        "test-chat",
        "test-embed",
        "test-slow",
        "test-busy",
        "test-broken",
        "test-cut-off",
        "test-withdrawn",
    } <= names


def test_busy_says_how_long_to_wait(client: openai.OpenAI) -> None:
    with pytest.raises(openai.RateLimitError) as e:
        client.chat.completions.create(model="test-busy", messages=HELLO)
    assert e.value.response.headers["retry-after"] == "1"


def test_broken_is_a_server_error(client: openai.OpenAI) -> None:
    with pytest.raises(openai.InternalServerError):
        client.chat.completions.create(model="test-broken", messages=HELLO)


def test_withdrawn_says_the_model_no_longer_exists(client: openai.OpenAI) -> None:
    with pytest.raises(openai.NotFoundError) as e:
        client.chat.completions.create(model="test-withdrawn", messages=HELLO)
    assert e.value.code == "model_not_found"


def test_an_unknown_model_is_refused_the_same_way(client: openai.OpenAI) -> None:
    with pytest.raises(openai.NotFoundError):
        client.chat.completions.create(model="gpt-unknown", messages=HELLO)


@pytest.fixture
def over_the_network() -> Iterator[openai.OpenAI]:
    """A cut-off connection only looks real over a real connection, so this runs a real server."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(load(TestModelSettings, {}))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield openai.OpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key="not-checked", max_retries=0)
    server.should_exit = True
    thread.join(5)


def test_a_stream_can_stop_halfway(over_the_network: openai.OpenAI) -> None:
    received: list[ChatCompletionChunk] = []
    with pytest.raises((httpx.HTTPError, openai.APIError)):
        for c in over_the_network.chat.completions.create(model="test-cut-off", messages=HELLO, stream=True):
            received.append(c)
    assert received, "some parts arrive before the stream stops"
    assert not [c for c in received if c.choices and c.choices[0].finish_reason], "it never says it finished"


def test_a_normal_answer_can_stop_halfway(over_the_network: openai.OpenAI) -> None:
    with pytest.raises(openai.APIConnectionError):
        over_the_network.chat.completions.create(model="test-cut-off", messages=HELLO)


def test_a_length_limit_cuts_the_answer_and_says_so(client: openai.OpenAI) -> None:
    r = client.chat.completions.create(model="test-chat", messages=HELLO, max_completion_tokens=3)
    assert r.choices[0].finish_reason == "length" and r.usage and r.usage.completion_tokens <= 3


def test_slow_answers_late(client: openai.OpenAI) -> None:
    start = time.monotonic()
    client.chat.completions.create(model="test-slow", messages=HELLO)
    assert time.monotonic() - start >= 0.2


def test_a_marker_in_the_message_works_with_any_model(client: openai.OpenAI) -> None:
    with pytest.raises(openai.RateLimitError):
        client.chat.completions.create(model="test-chat", messages=[{"role": "user", "content": "Hi [test:busy]"}])


def test_the_test_model_refuses_to_run_in_production() -> None:
    with pytest.raises(SettingsError) as e:
        load(TestModelSettings, {"ENVIRONMENT": "production"})
    assert e.value.problems == [
        "ENVIRONMENT is production, but the test model is still on. Replace it with real services,"
        " or set ALLOW_TRIAL_PARTS_IN_PRODUCTION=true if this is on purpose."
    ]
    assert load(TestModelSettings, {"ENVIRONMENT": "production", "ALLOW_TRIAL_PARTS_IN_PRODUCTION": "true"})
