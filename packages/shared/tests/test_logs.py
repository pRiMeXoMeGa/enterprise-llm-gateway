"""Log lines are JSON, carry the request ID, and never contain prompts, replies, keys, tokens or passwords."""

import io
import json
import logging
from collections.abc import Iterator

import pytest

from llm_shared.logs import configure, request_id

# Made up for this test, and joined at run time so the secret scan never sees a key-shaped text in the code.
FAKE_KEY = "gw_" + "uae_" + "9f3kQ2mZx81LwPq7Rt"
FAKE_PROVIDER_KEY = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUv12"
FAKE_PASSWORD = "hunter2" + "-made-up"
FAKE_PROMPT = "Please summarise the contract of Palm Clinics."


@pytest.fixture
def lines() -> Iterator[io.StringIO]:
    out = io.StringIO()
    configure("test", "info", stream=out)
    yield out
    logging.getLogger().handlers.clear()


def last(out: io.StringIO) -> dict[str, object]:
    record: dict[str, object] = json.loads(out.getvalue().splitlines()[-1])
    return record


def test_a_line_is_json_with_service_level_and_time(lines: io.StringIO) -> None:
    logging.getLogger("x").info("Started")
    line = last(lines)
    assert line["message"] == "Started" and line["service"] == "test" and line["level"] == "info"
    assert str(line["time"]).endswith("Z")


def test_the_request_id_is_added(lines: io.StringIO) -> None:
    token = request_id.set("0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55")
    try:
        logging.getLogger("x").info("Call received")
    finally:
        request_id.reset(token)
    assert last(lines)["request_id"] == "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"


def test_a_key_in_the_message_is_removed(lines: io.StringIO) -> None:
    logging.getLogger("x").info("Refused key %s and %s", FAKE_KEY, FAKE_PROVIDER_KEY)
    text = lines.getvalue()
    assert FAKE_KEY not in text and FAKE_PROVIDER_KEY not in text
    assert last(lines)["message"] == "Refused key [removed] and [removed]"


def test_a_sign_in_code_in_an_address_is_removed(lines: io.StringIO) -> None:
    """Microsoft sends the browser back with ?code=...&state=..., and the web server logs each address it serves."""
    path = "/api/v1/auth/microsoft/callback?code=MADEUPCODE0123456789abcdef&state=MADEUPSTATE0123456789"
    logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/1.1" %d', "2001:db8::1", "GET", path, 302)
    text = lines.getvalue()
    assert "MADEUPCODE" not in text and "MADEUPSTATE" not in text
    assert "callback?code=[removed]&state=[removed] HTTP/1.1" in str(last(lines)["message"])


def test_an_address_without_secrets_stays_as_it_is(lines: io.StringIO) -> None:
    logging.getLogger("uvicorn.access").info("GET /api/v1/organizations/x/domains?limit=5&cursor=abc")
    assert last(lines)["message"] == "GET /api/v1/organizations/x/domains?limit=5&cursor=abc"


def test_a_prompt_in_a_field_is_removed(lines: io.StringIO) -> None:
    logging.getLogger("x").info(
        "Call sent", extra={"prompt": FAKE_PROMPT, "messages": [{"role": "user", "content": FAKE_PROMPT}]}
    )
    assert FAKE_PROMPT not in lines.getvalue()
    assert last(lines)["prompt"] == "[removed]" and last(lines)["messages"] == "[removed]"


def test_secrets_inside_nested_fields_are_removed(lines: io.StringIO) -> None:
    logging.getLogger("x").info(
        "Retry", extra={"request": {"headers": {"Authorization": f"Bearer {FAKE_KEY}"}, "api_key": FAKE_KEY}}
    )
    assert FAKE_KEY not in lines.getvalue()


def test_bearer_tokens_and_passwords_in_addresses_are_removed(lines: io.StringIO) -> None:
    logging.getLogger("x").warning(
        "Bearer abc.def.ghi failed for postgresql://app_control:%s@postgres:5432/gateway", FAKE_PASSWORD
    )
    message = str(last(lines)["message"])
    assert "abc.def.ghi" not in message and FAKE_PASSWORD not in message
    assert "postgresql://app_control:[removed]@postgres:5432/gateway" in message


def test_counts_and_ids_stay(lines: io.StringIO) -> None:
    logging.getLogger("x").info(
        "Done", extra={"input_tokens": 812, "output_tokens": 64, "api_key_id": "k1", "model": "chat-default"}
    )
    line = last(lines)
    assert (line["input_tokens"], line["output_tokens"], line["api_key_id"], line["model"]) == (
        812,
        64,
        "k1",
        "chat-default",
    )


def test_an_error_trace_is_cleaned_too(lines: io.StringIO) -> None:
    try:
        raise ValueError(f"provider refused {FAKE_PROVIDER_KEY}")
    except ValueError:
        logging.getLogger("x").exception("Provider call failed")
    assert FAKE_PROVIDER_KEY not in lines.getvalue()
    assert "ValueError" in str(last(lines)["error"])
