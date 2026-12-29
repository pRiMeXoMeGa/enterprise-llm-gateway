"""Every service answers whether it is alive and whether it is ready."""

import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from llm_shared.health import Check, health_router
from llm_shared.logs import RequestIdMiddleware


async def works() -> None:
    return None


async def broken() -> None:
    raise ConnectionError("made-up failure with password=never-shown")


def client(checks: dict[str, Check]) -> TestClient:
    app = FastAPI()
    app.include_router(health_router(checks))
    app.add_middleware(RequestIdMiddleware)
    return TestClient(app)


def test_alive_needs_nothing_else() -> None:
    r = client({"database": broken}).get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "alive"}


def test_ready_when_every_check_works() -> None:
    r = client({"database": works, "valkey": works}).get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "checks": {"database": "ok", "valkey": "ok"}}


def test_not_ready_names_the_failed_part_without_details() -> None:
    r = client({"database": works, "valkey": broken}).get("/health/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "checks": {"database": "ok", "valkey": "failed"}}
    assert "never-shown" not in r.text


def test_every_reply_carries_a_request_id() -> None:
    r = client({}).get("/health/live")
    assert uuid.UUID(r.headers["x-request-id"]).version == 7


def test_a_valid_request_id_from_the_caller_is_kept() -> None:
    given = "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"
    assert client({}).get("/health/live", headers={"x-request-id": given}).headers["x-request-id"] == given


def test_a_strange_request_id_from_the_caller_is_replaced() -> None:
    r = client({}).get("/health/live", headers={"x-request-id": "<script>alert(1)</script>"})
    assert uuid.UUID(r.headers["x-request-id"]).version == 7
