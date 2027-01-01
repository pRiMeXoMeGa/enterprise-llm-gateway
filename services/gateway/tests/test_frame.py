"""Step 1.17: the frame for the nine steps of one call, and its traces. No prompt ever reaches a trace."""

import asyncio
import base64
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from conftest import write_secret
from llm_gateway.app import create_app
from llm_gateway.call import Call
from llm_gateway.call.attempt import attempt
from llm_gateway.call.identify import Identifier
from llm_gateway.errors import GatewayError
from llm_gateway.frame import Stage, handle, stages
from llm_gateway.published import PublishedSettings
from llm_gateway.settings import GatewaySettings
from llm_gateway.tokens import Tokens
from llm_gateway.traces import start_traces
from llm_shared.published_settings import Verifier, new_key_pair
from llm_shared.secret_store import new_key
from llm_shared.settings import SettingsError, load

PROMPT = "Tell me the secret plan for Aurora Bakery"  # made up; must never be in a trace
NOBODY = PublishedSettings(Verifier([new_key_pair()[1]]), Path("unused"), "test")


async def no_fetch(_: str) -> object:
    raise AssertionError("no token issuer is asked in these tests")


STAGES = stages(Identifier(NOBODY, "uae", Tokens(NOBODY, [], no_fetch)))


def store(tmp_path: Path) -> dict[str, str]:
    return {
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
        "SETTINGS_PUBLIC_KEY_FILE": write_secret(tmp_path, "settings_public_key", new_key_pair()[1]),
        "SETTINGS_FOLDER": str(tmp_path / "settings"),
    }


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def traced() -> tuple[TracerProvider, InMemorySpanExporter]:
    spans = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    return provider, spans


def names(spans: InMemorySpanExporter) -> list[str]:
    return [s.name for s in spans.get_finished_spans()]


def text_of(span: ReadableSpan) -> str:
    text: str = span.to_json()
    return text


def test_there_is_one_module_for_each_of_the_nine_steps_in_their_order() -> None:
    assert [s.name for s in STAGES] == [
        "identify",
        "check",
        "route",
        "estimate",
        "reserve",
        "attempt",
        "reply",
        "settle",
        "record",
    ]
    assert len({s.run.__module__ for s in STAGES}) == 9


def run_with(stages: list[Stage], call: Call) -> tuple[list[str], InMemorySpanExporter, GatewayError | None]:
    provider, spans = traced()
    ran: list[str] = []

    def step(name: str, inner: Stage) -> Stage:
        async def run(c: Call) -> None:
            ran.append(name)
            await inner.run(c)

        return Stage(name, run)

    caught = None
    try:
        asyncio.run(handle(call, [step(s.name, s) for s in stages], provider.get_tracer("test")))
    except GatewayError as e:
        caught = e
    return ran, spans, caught


async def nothing(_: Call) -> None:
    return None


def quiet(name: str) -> Stage:
    return Stage(name, nothing)


def test_every_step_runs_in_order_each_with_its_own_span_under_one_call() -> None:
    ran, spans, caught = run_with([quiet(s.name) for s in STAGES], Call("chat", "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"))
    assert caught is None
    assert ran == [s.name for s in STAGES]
    finished = spans.get_finished_spans()
    root = next(s for s in finished if s.name == "call")
    assert (
        root.attributes is not None and root.attributes["gateway.request_id"] == "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"
    )
    steps = [s for s in finished if s.name != "call"]
    assert [s.name for s in steps] == [f"step {s.name}" for s in STAGES]
    assert all(s.parent is not None and s.parent.span_id == root.context.span_id for s in steps)


def failing(name: str, code: str) -> Stage:
    async def run(_: Call) -> None:
        raise GatewayError(code)

    return Stage(name, run)


def identifies(name: str) -> Stage:
    async def run(call: Call) -> None:
        call.identified = True

    return Stage(name, run)


def reserves(name: str) -> Stage:
    async def run(call: Call) -> None:
        call.reserved = True

    return Stage(name, run)


def test_an_unknown_caller_stops_at_once_and_nothing_is_saved() -> None:
    stages = [failing("identify", "invalid_key"), *[quiet(s.name) for s in STAGES[1:]]]
    ran, spans, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == "invalid_key"
    assert ran == ["identify"]  # "not saved": the caller was never identified
    root = next(s for s in spans.get_finished_spans() if s.name == "call")
    assert root.attributes is not None and root.attributes["gateway.error_code"] == "invalid_key"


def test_a_refused_call_of_a_known_caller_is_still_recorded() -> None:
    stages = [identifies("identify"), failing("check", "tag_required"), *[quiet(s.name) for s in STAGES[2:]]]
    ran, _, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == "tag_required"
    assert ran == ["identify", "check", "record"]  # nothing was reserved, so nothing is given back


def test_a_failure_after_the_reservation_gives_it_back_and_is_recorded() -> None:
    stages = [
        identifies("identify"),
        *[quiet(s.name) for s in STAGES[1:4]],
        reserves("reserve"),
        failing("attempt", "provider_error"),
        *[quiet(s.name) for s in STAGES[6:]],
    ]
    ran, _, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == "provider_error"
    assert ran == ["identify", "check", "route", "estimate", "reserve", "attempt", "settle", "record"]


def test_an_error_after_the_caller_is_known_is_kept_for_the_record() -> None:
    seen: list[str | None] = []

    async def records(call: Call) -> None:
        seen.append(call.error)

    stages = [
        identifies("identify"),
        failing("check", "tag_required"),
        *[quiet(s.name) for s in STAGES[2:8]],
        Stage("record", records),
    ]
    run_with(stages, Call("chat", "r"))
    assert seen == ["tag_required"]


@pytest.mark.parametrize("code", ["request_in_progress", "idempotency_mismatch"])
def test_a_repeated_call_is_not_saved_again(code: str) -> None:
    """The API file marks these "not saved": the first call with the same key is the one recorded."""
    stages = [identifies("identify"), quiet("check"), *[quiet(s.name) for s in STAGES[2:]]]
    wait = 1 if code == "request_in_progress" else None

    async def fail(_: Call) -> None:
        raise GatewayError(code, retry_after=wait)

    stages[1] = Stage("check", fail)
    ran, _, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == code
    assert ran == ["identify", "check"]


def test_a_cancelled_call_still_gives_back_its_reservation_and_is_recorded() -> None:
    """For example when the caller goes away while the reply is streaming."""

    async def cancelled(_: Call) -> None:
        raise asyncio.CancelledError

    stages = [
        identifies("identify"),
        *[quiet(s.name) for s in STAGES[1:4]],
        reserves("reserve"),
        quiet("attempt"),
        Stage("reply", cancelled),
        *[quiet(s.name) for s in STAGES[7:]],
    ]
    provider, _ = traced()
    ran: list[str] = []

    def step(inner: Stage) -> Stage:
        async def run(c: Call) -> None:
            ran.append(inner.name)
            await inner.run(c)

        return Stage(inner.name, run)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(handle(Call("chat", "r"), [step(s) for s in stages], provider.get_tracer("test")))
    assert ran[-2:] == ["settle", "record"]


def test_a_failed_attempt_leaves_no_words_in_its_span() -> None:
    async def tries(call: Call) -> None:
        with attempt(call, "deployment-a"):
            raise RuntimeError(PROMPT)

    stages = [*[quiet(s.name) for s in STAGES[:5]], Stage("attempt", tries), *[quiet(s.name) for s in STAGES[6:]]]
    _, spans, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == "gateway_error"
    assert "attempt" in names(spans)
    assert all(PROMPT not in text_of(s) for s in spans.get_finished_spans())


def test_each_attempt_is_its_own_span_and_is_counted_apart_from_the_request() -> None:
    async def two_tries(call: Call) -> None:
        with attempt(call, "deployment-a"):
            pass
        with attempt(call, "deployment-b"):
            pass

    stages = [*[quiet(s.name) for s in STAGES[:5]], Stage("attempt", two_tries), *[quiet(s.name) for s in STAGES[6:]]]
    call = Call("chat", "r")
    _, spans, _ = run_with(stages, call)
    assert call.attempts == 2
    finished = spans.get_finished_spans()
    step = next(s for s in finished if s.name == "step attempt")
    tries = [s for s in finished if s.name == "attempt"]
    assert [t.attributes["gateway.attempt"] for t in tries if t.attributes] == [1, 2]
    assert all(t.parent is not None and t.parent.span_id == step.context.span_id for t in tries)


def test_a_crash_is_a_gateway_error_and_its_words_never_reach_a_trace() -> None:
    async def crash(_: Call) -> None:
        raise RuntimeError(PROMPT)

    stages = [crash_stage := Stage("identify", crash), *[quiet(s.name) for s in STAGES[1:]]]
    assert crash_stage.name == "identify"
    _, spans, caught = run_with(stages, Call("chat", "r"))
    assert caught is not None and caught.code == "gateway_error"
    assert all(PROMPT not in text_of(s) for s in spans.get_finished_spans())


def gateway(tmp_path: Path, **more: str) -> TestClient:
    settings = load(
        GatewaySettings,
        {
            "VALKEY_HOST": "127.0.0.1",
            "VALKEY_PORT": str(free_port()),
            "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
            **store(tmp_path),
            **more,
        },
    )
    return TestClient(create_app(settings))


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/responses", "/v1/embeddings"])
def test_a_call_without_a_known_key_is_refused_in_the_standard_shape(tmp_path: Path, path: str) -> None:
    with gateway(tmp_path) as client:
        r = client.post(path, json={"model": "chat", "input": PROMPT}, headers={"Authorization": "Bearer made-up"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_key"
    assert r.headers["x-should-retry"] == "false"
    assert PROMPT not in r.text


def test_a_real_call_leaves_a_trace_without_the_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider, spans = traced()
    monkeypatch.setattr("llm_gateway.app.start_traces", lambda _: (provider.get_tracer("test"), provider.shutdown))
    with gateway(tmp_path, TRACES_URL="http://localhost:4318/v1/traces") as client:
        r = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": PROMPT}]})
    assert r.status_code == 401
    assert "call" in names(spans)
    root = next(s for s in spans.get_finished_spans() if s.name == "call")
    assert root.attributes is not None and root.attributes["gateway.request_id"] == r.headers["x-request-id"]
    assert all(PROMPT not in text_of(s) for s in spans.get_finished_spans())


def test_traces_are_off_unless_an_address_is_set(tmp_path: Path) -> None:
    settings = load(
        GatewaySettings,
        {"VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"), **store(tmp_path)},
    )
    assert settings.traces_url is None
    empty = {"VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"), "TRACES_URL": "", **store(tmp_path)}
    assert load(GatewaySettings, empty).traces_url is None  # as compose passes it when it is not set
    tracer, stop = start_traces(settings)
    with tracer.start_as_current_span("call") as span:
        assert not span.is_recording()
    stop()


def test_a_traces_address_outside_the_region_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match=r"TRACES_URL points at 'traces\.example\.org'"):
        load(
            GatewaySettings,
            {
                "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
                "TRACES_URL": "https://traces.example.org/v1/traces",
                **store(tmp_path),
            },
        )
