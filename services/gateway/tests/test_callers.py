"""Step 1.18: the Gateway finds who calls from a key or a token, and lists exactly the models a key may use."""

import asyncio
import base64
import hashlib
import socket
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
import uvicorn
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import ECKey, RSAKey

from conftest import write_secret
from llm_gateway.app import create_app
from llm_gateway.call import Call
from llm_gateway.call.identify import Identifier
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings
from llm_gateway.settings import GatewaySettings
from llm_gateway.tokens import Tokens, web_fetch
from llm_shared.published_settings import Signer, Verifier, new_key_pair
from llm_shared.secret_store import new_key
from llm_shared.settings import load

PRIVATE, PUBLIC = new_key_pair()
SIGNER = Signer(PRIVATE)
ORG, PROJECT, TEAM, OTHER_TEAM = (uuid.uuid4() for _ in range(4))
CHAT, EMBED, RETIRED, NOT_SERVED, NOT_ALLOWED = (uuid.uuid4() for _ in range(5))
ISSUER = "https://login.example.com/tenant-1/v2.0"  # made up
AUDIENCE = f"http://localhost:8080/organizations/{ORG}"
ACCOUNT = uuid.uuid4()


def a_key(region: str = "uae") -> str:
    return f"gw_{region}_" + base64.urlsafe_b64encode(uuid.uuid4().bytes * 2).decode().rstrip("=")


def model(id: uuid.UUID, name: str, kind: str = "chat", lifecycle: str = "available") -> dict[str, Any]:
    return {
        "id": str(id),
        "name": name,
        "kind": kind,
        "lifecycle": lifecycle,
        "vector_space": None,
        "provider": "test-model",
        "retires_on": None,
        "created": 1798470000,
        "context_tokens": 8000,
        "max_output_tokens": 1000,
        "input_media": ["text"],
        "supports_tools": False,
    }


def key_row(key: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "fingerprint": hashlib.sha256(key.encode()).hexdigest(),
        "project_id": str(PROJECT),
        "team_id": str(TEAM),
        "user_id": str(uuid.uuid4()),
        "service_account_id": None,
        "allowed_ips": [],
        "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "model_ids": [],
        **fields,
    }


def snapshot(keys: list[dict[str, Any]], workloads: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    models = [
        model(CHAT, "test-chat"),
        model(EMBED, "test-embed", "embedding"),
        model(RETIRED, "old-chat", lifecycle="retired"),
        model(NOT_SERVED, "not-served"),
        model(NOT_ALLOWED, "not-for-this-project"),
    ]
    served = [CHAT, EMBED, RETIRED, NOT_ALLOWED]
    return {
        "organization": {"status": "active"},
        "models": models,
        "deployments": [{"id": str(uuid.uuid4()), "model_id": str(m), "account_id": str(ACCOUNT)} for m in served],
        "project_models": [
            {"project_id": str(PROJECT), "model_id": str(m), "expires_at": None}
            for m in (CHAT, EMBED, RETIRED, NOT_SERVED)
        ],
        "projects": [{"id": str(PROJECT)}],
        "teams": [{"id": str(TEAM), "project_id": str(PROJECT), "name": "Blue"}],
        "api_keys": keys,
        "workloads": workloads or [],
    }


def holding(tmp_path: Path, version: int, snap: dict[str, Any]) -> PublishedSettings:
    published = PublishedSettings(Verifier([PUBLIC]), tmp_path / "settings", "test")
    from llm_shared.published_settings import to_text

    assert published.offer(ORG, to_text(SIGNER.sign(ORG, version, snap)))
    return published


async def no_fetch(_: str) -> object:
    raise AssertionError("no token issuer is asked here")


def identify(published: PublishedSettings, key: str, ip: str = "10.0.0.5", tokens: Tokens | None = None) -> Call:
    call = Call("chat", "r", authorization=f"Bearer {key}", client_ip=ip)
    identifier = Identifier(published, "uae", tokens or Tokens(published, [], no_fetch))
    asyncio.run(identifier.run(call))
    return call


def refused(published: PublishedSettings, key: str, **more: Any) -> tuple[str, bool]:
    call = Call("chat", "r", authorization=f"Bearer {key}", client_ip=more.get("ip", "10.0.0.5"))
    identifier = Identifier(published, "uae", more.get("tokens") or Tokens(published, [], no_fetch))
    with pytest.raises(GatewayError) as caught:
        asyncio.run(identifier.run(call))
    return caught.value.code, call.identified


def test_a_known_key_names_its_organization_project_team_and_owner(tmp_path: Path) -> None:
    key = a_key()
    row = key_row(key, model_ids=[str(CHAT)])
    call = identify(holding(tmp_path, 1, snapshot([row])), key)
    assert call.identified and call.caller is not None
    assert (call.caller.organization_id, call.caller.project_id, call.caller.team_id) == (ORG, PROJECT, TEAM)
    assert str(call.caller.user_id) == row["user_id"] and str(call.caller.api_key_id) == row["id"]
    assert call.caller.model_ids == frozenset({CHAT})


def test_a_key_of_another_region_is_told_so_and_an_unknown_one_is_invalid(tmp_path: Path) -> None:
    published = holding(tmp_path, 1, snapshot([key_row(a_key())]))
    assert refused(published, a_key("eu")) == ("wrong_region", False)
    assert refused(published, a_key()) == ("invalid_key", False)
    for header in ("", "Basic abc", "Bearer "):
        call = Call("chat", "r", authorization=header)
        with pytest.raises(GatewayError, match="invalid_key"):
            asyncio.run(Identifier(published, "uae", Tokens(published, [], no_fetch)).run(call))


def test_a_key_past_its_end_is_invalid(tmp_path: Path) -> None:
    key = a_key()
    ended = key_row(key, expires_at=(datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    assert refused(holding(tmp_path, 1, snapshot([ended])), key) == ("invalid_key", False)


def test_a_key_left_out_of_the_next_version_stops_at_once(tmp_path: Path) -> None:
    """As when it is revoked, or its owner, project or organization stops: Control leaves it out."""
    key = a_key()
    published = holding(tmp_path, 1, snapshot([key_row(key)]))
    assert identify(published, key).identified
    from llm_shared.published_settings import to_text

    assert published.offer(ORG, to_text(SIGNER.sign(ORG, 2, snapshot([]))))
    assert refused(published, key) == ("invalid_key", False)
    assert published.offer(ORG, to_text(SIGNER.sign(ORG, 3, {"organization": {"status": "suspended"}})))
    assert refused(published, key) == ("invalid_key", False)


def test_a_key_limited_to_addresses_refuses_others_and_the_call_is_recorded(tmp_path: Path) -> None:
    key = a_key()
    published = holding(tmp_path, 1, snapshot([key_row(key, allowed_ips=["10.1.0.0/16", "2001:db8::/32"])]))
    assert identify(published, key, ip="10.1.200.7").identified
    assert identify(published, key, ip="2001:db8::1").identified
    assert refused(published, key, ip="10.2.0.1") == ("address_not_allowed", True)
    assert refused(published, key, ip="") == ("address_not_allowed", True)


# Tokens ----------------------------------------------------------------------------------------------------------


class Issuer:
    """A made-up token issuer, answered without any network."""

    def __init__(self, key: Any, keys_at: str = ISSUER + "/keys") -> None:
        self.key, self.keys_at = key, keys_at
        self.asked: list[str] = []

    async def fetch(self, address: str) -> Any:
        self.asked.append(address)
        if address == ISSUER + "/.well-known/openid-configuration":
            return {"issuer": ISSUER, "jwks_uri": self.keys_at}
        if address == self.keys_at:
            return {"keys": [self.key.as_dict(private=False)]}
        raise AssertionError(address)

    def token(self, key: Any = None, alg: str = "RS256", **claims: Any) -> str:
        now = int(time.time())
        body = {"iss": ISSUER, "sub": "app-1", "aud": AUDIENCE, "iat": now, "exp": now + 600, **claims}
        return jwt.encode({"alg": alg, "kid": (key or self.key).kid}, body, key or self.key)


WORKLOAD = {
    "id": str(uuid.uuid4()),
    "issuer": ISSUER,
    "subject": "app-1",
    "audience": AUDIENCE,
    "service_account_id": str(uuid.uuid4()),
    "project_id": str(PROJECT),
}


def with_workload(tmp_path: Path, issuer: Issuer) -> tuple[PublishedSettings, Tokens]:
    published = holding(tmp_path, 1, snapshot([], [WORKLOAD]))
    return published, Tokens(published, ["login.example.com"], issuer.fetch)


def rsa() -> RSAKey:
    return RSAKey.generate_key(2048, parameters={"kid": uuid.uuid4().hex})


def test_a_token_of_an_approved_workload_acts_as_its_service_account(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published, tokens = with_workload(tmp_path, issuer)
    call = identify(published, issuer.token(), tokens=tokens)
    assert call.caller is not None
    assert (call.caller.organization_id, call.caller.project_id) == (ORG, PROJECT)
    assert str(call.caller.service_account_id) == WORKLOAD["service_account_id"]
    assert call.caller.team_id is None and call.caller.api_key_id is None
    ec = ECKey.generate_key("P-256", parameters={"kid": uuid.uuid4().hex})
    issuer_ec = Issuer(ec)
    published, tokens = with_workload(tmp_path / "ec", issuer_ec)
    assert identify(published, issuer_ec.token(alg="ES256"), tokens=tokens).identified


def test_a_token_names_a_team_of_its_project_or_is_refused(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published, tokens = with_workload(tmp_path, issuer)
    identifier = Identifier(published, "uae", tokens)
    call = Call("chat", "r", authorization=f"Bearer {issuer.token()}", asked_team=str(TEAM), asked_project=str(PROJECT))
    asyncio.run(identifier.run(call))
    assert call.caller is not None and call.caller.team_id == TEAM
    for team, project in ((str(OTHER_TEAM), None), (None, str(uuid.uuid4()))):
        call = Call("chat", "r", authorization=f"Bearer {issuer.token()}", asked_team=team, asked_project=project)
        with pytest.raises(GatewayError) as caught:
            asyncio.run(identifier.run(call))
        assert caught.value.code == "invalid_request"


@pytest.mark.parametrize(
    "what",
    [
        "another audience",
        "another subject",
        "signed by someone else",
        "a day and more",
        "ended",
        "no end",
        "not a token",
    ],
)
def test_a_token_that_is_not_right_in_any_way_is_refused(tmp_path: Path, what: str) -> None:
    issuer = Issuer(rsa())
    published, tokens = with_workload(tmp_path, issuer)
    now = int(time.time())
    makers: dict[str, Callable[[], str]] = {
        "another audience": lambda: issuer.token(aud=f"http://localhost:8080/organizations/{uuid.uuid4()}"),
        "another subject": lambda: issuer.token(sub="app-2"),
        "signed by someone else": lambda: issuer.token(
            key=RSAKey.generate_key(2048, parameters={"kid": issuer.key.kid})
        ),
        "a day and more": lambda: issuer.token(iat=now, exp=now + 25 * 3600),
        "ended": lambda: issuer.token(iat=now - 900, exp=now - 300),
        "no end": lambda: jwt.encode(
            {"alg": "RS256", "kid": issuer.key.kid}, {"iss": ISSUER, "sub": "app-1", "aud": AUDIENCE}, issuer.key
        ),
        "not a token": lambda: "not.a.token",
    }
    token = makers[what]()
    assert refused(published, token, tokens=tokens) == ("invalid_key", False)


def test_a_token_is_refused_when_its_issuer_or_keys_are_not_on_the_region_list(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published = holding(tmp_path, 1, snapshot([], [WORKLOAD]))
    assert refused(published, issuer.token(), tokens=Tokens(published, [], issuer.fetch)) == ("invalid_key", False)
    assert issuer.asked == []  # nothing is fetched from an issuer that is not listed
    elsewhere = Issuer(issuer.key, keys_at="https://keys.elsewhere.example/keys")
    tokens = Tokens(published, ["login.example.com"], elsewhere.fetch)
    assert refused(published, elsewhere.token(), tokens=tokens) == ("invalid_key", False)
    assert "https://keys.elsewhere.example/keys" not in elsewhere.asked


def test_the_issuers_keys_are_kept_and_not_fetched_for_every_call(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published, tokens = with_workload(tmp_path, issuer)
    for _ in range(3):
        identify(published, issuer.token(), tokens=tokens)
    assert len(issuer.asked) == 2  # the OpenID address and the keys, once


# Models ----------------------------------------------------------------------------------------------------------


def store(tmp_path: Path) -> dict[str, str]:
    return {
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
        "SETTINGS_PUBLIC_KEY_FILE": write_secret(tmp_path, "settings_public_key", PUBLIC),
        "SETTINGS_FOLDER": str(tmp_path / "settings"),
        "VALKEY_HOST": "127.0.0.1",
        "VALKEY_PORT": str(free_port()),
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
    }


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def gateway_holding(tmp_path: Path, snap: dict[str, Any]) -> GatewaySettings:
    """A Gateway whose disk holds this version, so it starts with it, as after a restart."""
    holding(tmp_path, 1, snap)
    return load(GatewaySettings, store(tmp_path))


def test_list_models_shows_exactly_what_a_key_may_use(tmp_path: Path) -> None:
    every, limited = a_key(), a_key()
    snap = snapshot([key_row(every), key_row(limited, model_ids=[str(EMBED)])])
    with TestClient(create_app(gateway_holding(tmp_path, snap))) as client:
        listed = client.get("/v1/models", headers={"Authorization": f"Bearer {every}"})
        assert listed.status_code == 200, listed.text
        assert listed.json()["object"] == "list"
        # Not retired, served by a connected model, and allowed for the project.
        assert [m["id"] for m in listed.json()["data"]] == ["test-chat", "test-embed"]
        only = client.get("/v1/models", headers={"Authorization": f"Bearer {limited}"}).json()["data"]
        assert [m["id"] for m in only] == ["test-embed"]
        one = client.get("/v1/models/test-chat", headers={"Authorization": f"Bearer {every}"})
        assert one.json() == {**listed.json()["data"][0]}
        assert one.json()["gateway"]["kind"] == "chat" and one.json()["owned_by"] == "gateway"
        missing = client.get("/v1/models/test-chat", headers={"Authorization": f"Bearer {limited}"})
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "model_not_found"
        nobody = client.get("/v1/models", headers={"Authorization": "Bearer gw_uae_made-up"})
        assert nobody.status_code == 401 and nobody.json()["error"]["code"] == "invalid_key"


@pytest.fixture
def running(tmp_path: Path) -> Iterator[tuple[str, str]]:
    key = a_key()
    settings = gateway_holding(tmp_path, snapshot([key_row(key)]))
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    started = time.monotonic()
    while not server.started:
        assert time.monotonic() - started < 10
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/v1", key
    server.should_exit = True
    thread.join(10)


def test_the_official_openai_library_lists_the_models_of_a_key(running: tuple[str, str]) -> None:
    address, key = running
    client = openai.OpenAI(base_url=address, api_key=key, max_retries=0)
    assert [m.id for m in client.models.list()] == ["test-chat", "test-embed"]
    assert client.models.retrieve("test-embed").id == "test-embed"
    with pytest.raises(openai.AuthenticationError):
        openai.OpenAI(base_url=address, api_key="gw_uae_made-up", max_retries=0).models.list()


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_an_issuer_that_is_down_is_asked_at_most_once_a_minute(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published = holding(tmp_path, 1, snapshot([], [WORKLOAD]))
    asked: list[str] = []

    async def down(address: str) -> Any:
        asked.append(address)
        raise ValueError("unreachable")

    clock = Clock()
    tokens = Tokens(published, ["login.example.com"], down, clock=clock)
    for _ in range(20):
        assert refused(published, issuer.token(), tokens=tokens) == ("invalid_key", False)
    assert len(asked) == 1
    clock.now += 61
    refused(published, issuer.token(), tokens=tokens)
    assert len(asked) == 2


def test_old_keys_are_used_while_the_issuer_is_down_without_asking_it_for_every_call(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published = holding(tmp_path, 1, snapshot([], [WORKLOAD]))
    clock = Clock()
    up = True

    async def fetch(address: str) -> Any:
        if not up:
            issuer.asked.append("down")
            raise ValueError("unreachable")
        return await issuer.fetch(address)

    tokens = Tokens(published, ["login.example.com"], fetch, clock=clock)
    identify(published, issuer.token(), tokens=tokens)
    up, clock.now = False, clock.now + 3601
    for _ in range(10):
        assert identify(published, issuer.token(), tokens=tokens).identified
    assert issuer.asked.count("down") == 1


def test_calls_arriving_together_fetch_an_issuers_keys_once(tmp_path: Path) -> None:
    issuer = Issuer(rsa())
    published = holding(tmp_path, 1, snapshot([], [WORKLOAD]))

    async def slow(address: str) -> Any:
        await asyncio.sleep(0.05)
        return await issuer.fetch(address)

    tokens = Tokens(published, ["login.example.com"], slow)
    identifier = Identifier(published, "uae", tokens)

    async def many() -> None:
        calls = [Call("chat", "r", authorization=f"Bearer {issuer.token()}") for _ in range(50)]
        await asyncio.gather(*(identifier.run(c) for c in calls))
        assert all(c.identified for c in calls)

    asyncio.run(many())
    assert len(issuer.asked) == 2  # the OpenID address and the keys


def test_an_issuers_answer_is_read_within_a_size_and_a_time_limit() -> None:
    async def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"[" + b"0," * 600_000 + b"0]")

    async def dripping(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            for _ in range(100):
                await asyncio.sleep(0.05)
                yield b" "

        return httpx.Response(200, content=body())

    async def ask(handler: Any) -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await web_fetch(client, seconds=0.5)("https://login.example.com/keys")

    with pytest.raises(ValueError, match="too large"):
        asyncio.run(ask(huge))
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        asyncio.run(ask(dripping))
    assert time.monotonic() - started < 2


def test_a_new_version_of_one_organization_leaves_the_keys_of_others_alone(tmp_path: Path) -> None:
    from llm_shared.published_settings import to_text

    other = uuid.uuid4()
    mine, theirs, newer = a_key(), a_key(), a_key()
    published = holding(tmp_path, 1, snapshot([key_row(mine)]))
    assert published.offer(other, to_text(SIGNER.sign(other, 1, snapshot([key_row(theirs)]))))
    assert published.offer(ORG, to_text(SIGNER.sign(ORG, 2, snapshot([key_row(newer)]))))
    assert refused(published, mine) == ("invalid_key", False)
    found = identify(published, theirs).caller
    assert found is not None and found.organization_id == other
    found = identify(published, newer).caller
    assert found is not None and found.organization_id == ORG
