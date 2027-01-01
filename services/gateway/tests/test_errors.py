"""Step 1.17: all 22 error codes of the Gateway, with the right status, x-should-retry and Retry-After."""

from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from llm_gateway.errors import ERRORS, GatewayError, install_errors
from llm_shared.logs import RequestIdMiddleware

API = Path(__file__).resolve().parents[3] / "api" / "gateway.openapi.yaml"


def listed() -> list[dict[str, object]]:
    found: list[dict[str, object]] = yaml.safe_load(API.read_text(encoding="utf-8"))["x-error-codes"]
    return found


def test_the_gateway_knows_exactly_the_22_errors_of_its_api_file() -> None:
    assert len(listed()) == 22
    assert {e["code"]: (e["status"], e["type"], e["retry"], e["recorded_as"]) for e in listed()} == {
        code: (e.status, e.type, e.retry, e.recorded_as or "not saved") for code, e in ERRORS.items()
    }


def app_raising(error: GatewayError) -> TestClient:
    app = FastAPI()
    install_errors(app)

    @app.get("/boom")
    def boom() -> None:
        raise error

    app.add_middleware(RequestIdMiddleware)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("code", sorted(e["code"] for e in listed()))  # type: ignore[type-var]
def test_every_error_answers_in_the_same_shape_with_its_status_and_retry(code: str) -> None:
    wait = 7 if ERRORS[code].waits else None
    r = app_raising(GatewayError(code, retry_after=wait)).get("/boom")
    known = ERRORS[code]
    assert r.status_code == known.status
    body = r.json()["error"]
    assert (body["code"], body["type"], body["param"]) == (code, known.type, None)
    assert body["message"] == known.message
    assert body["gateway"] == {"request_id": r.headers["x-request-id"], "should_retry": known.retry}
    assert r.headers["x-should-retry"] == ("true" if known.retry else "false")
    assert r.headers.get("retry-after") == (None if wait is None else "7")


def test_the_errors_that_say_wait_are_the_ones_the_api_file_says() -> None:
    waiting = {code for code, e in ERRORS.items() if e.waits}
    assert waiting == {"limit_reached", "provider_busy", "request_in_progress"}


def test_a_wait_is_refused_for_an_error_that_does_not_wait_and_needed_for_one_that_does() -> None:
    with pytest.raises(ValueError):
        GatewayError("invalid_key", retry_after=3)
    with pytest.raises(ValueError):
        GatewayError("limit_reached", retry_after=0)
    with pytest.raises(ValueError):
        GatewayError("limit_reached")  # its message says "Wait for Retry-After", so it must give one


def test_an_unknown_code_is_refused() -> None:
    with pytest.raises(KeyError):
        GatewayError("made_up_code")


def test_a_message_and_the_field_at_fault_can_be_given() -> None:
    r = app_raising(GatewayError("unsupported_field", param="logit_bias", message="logit_bias is not allowed.")).get(
        "/boom"
    )
    assert r.json()["error"]["param"] == "logit_bias"
    assert r.json()["error"]["message"] == "logit_bias is not allowed."


def test_an_unknown_address_or_method_answers_in_the_same_shape() -> None:
    app = FastAPI()
    install_errors(app)

    @app.post("/v1/chat/completions")
    def chat() -> None:
        return None

    app.add_middleware(RequestIdMiddleware)
    client = TestClient(app, raise_server_exceptions=False)
    for r, status in ((client.get("/v1/chat/completions"), 405), (client.post("/v1/nothing-here"), 404)):
        assert r.status_code == status
        assert r.json()["error"]["code"] == "invalid_request"
        assert r.json()["error"]["gateway"]["request_id"] == r.headers["x-request-id"]
        assert r.headers["x-should-retry"] == "false"


def test_a_crash_is_logged_without_its_words(caplog: pytest.LogCaptureFixture) -> None:
    app = FastAPI()
    install_errors(app)

    @app.get("/crash")
    def crash() -> None:
        raise ValueError("input_value='Summarise the merger plan of Aurora Bakery'")  # made up

    app.add_middleware(RequestIdMiddleware)
    with caplog.at_level("ERROR"):
        TestClient(app, raise_server_exceptions=False).get("/crash")
    logged = "\n".join(caplog.messages) + "".join(str(r.__dict__) for r in caplog.records)
    assert "ValueError" in logged and "crash" in logged  # what and where
    assert "Aurora Bakery" not in logged


def test_a_crash_answers_as_a_gateway_error_without_any_detail() -> None:
    app = FastAPI()
    install_errors(app)

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("secret-looking detail sk-made-up")

    app.add_middleware(RequestIdMiddleware)
    r = TestClient(app, raise_server_exceptions=False).get("/crash")
    assert r.status_code == 500 and r.json()["error"]["code"] == "gateway_error"
    assert "sk-made-up" not in r.text
    assert r.headers["x-should-retry"] == "true"
    assert r.json()["error"]["gateway"]["request_id"] == r.headers["x-request-id"]
