"""The one small call that tests a provider account: it lists the models, which costs nothing and uses no tokens.

Where a call may go is decided twice. Before: the address must be one the region lists, or our own server on the
private network. Then, just before the call: the name is looked up, and every address it leads to is checked, so a
name cannot lead to an internal system or to the cloud machine's own key service. The call then goes to exactly the
address that was checked, with the name kept for the certificate, so the name cannot change in between.

A redirect is never followed, and the answer's text is never shown or logged: some services repeat what they were
sent, and that could be the secret. The answer says only what went wrong, in plain words.
"""

import asyncio
import logging
import socket
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from llm_shared.region import (
    Region,
    looked_up_address_refusal,
    provider_address_refusal,
    provider_allowed_here,
    split_address,
)

log = logging.getLogger(__name__)

# Connections this release can test. The others come with their own formats in step 1.21.
READY = frozenset({"test_model", "openai", "openai_compatible"})

type LookUp = Callable[[str, int], Awaitable[list[str]]]


@dataclass(frozen=True)
class Target:
    connection_type: str
    endpoint_host: str
    base_path: str
    is_self_hosted: bool
    plain_http: bool  # only our own server without a key: a key never travels unencrypted


@dataclass(frozen=True)
class Route:
    """Where a checked call goes: the checked addresses, in turn, with the name kept for the certificate."""

    bases: list[str]
    headers: dict[str, str]
    extensions: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    """What a small call brought back. The data is read by code only: never shown, logged or stored."""

    status: int
    data: dict[str, Any]
    took_ms: int


@dataclass(frozen=True)
class Answer:
    is_working: bool
    message: str


async def look_up(host: str, port: int) -> list[str]:
    """Every address the name leads to, in the order the system gives them."""
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(f[4][0]) for f in found))


def sendable(secret: SecretStr) -> bool:
    """A secret that fits in a header: printable ASCII only. Anything else is refused before it is used, because
    the error an HTTP library raises for it names a character of the secret."""
    text = secret.get_secret_value()
    return text.isascii() and text.isprintable() and " " not in text


class ProviderCalls:
    def __init__(
        self,
        region: Region,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        look_up: LookUp = look_up,
        seconds: float = 10.0,
        verify: ssl.SSLContext | bool = True,
    ) -> None:
        self._verify = verify  # the usual authorities; a test adds its made-up one
        self._region, self._transport, self._look_up, self._seconds = region, transport, look_up, seconds

    async def _route(self, target: Target, secret: SecretStr | None) -> Route | Answer:
        """Where exactly a call may go, after every check, or why it may not go anywhere."""
        if target.connection_type not in READY:
            return Answer(False, "Connections to this provider come in a later step.")
        own = target.is_self_hosted
        if (refusal := provider_address_refusal(target.endpoint_host, own_server=own)) is not None:
            return Answer(False, refusal)
        if not provider_allowed_here(target.endpoint_host, self._region, own_server=own):
            return Answer(False, "The region does not list this address, so no call goes there.")
        if secret is not None and not sendable(secret):
            return Answer(False, "The secret has characters a provider cannot accept.")
        plain = own and target.plain_http
        if plain and secret is not None:
            return Answer(False, "A secret is never sent without encryption. Use an https address.")
        host, port = split_address(target.endpoint_host)
        port = port or (80 if plain else 443)
        try:
            addresses = await self._look_up(host, port)
        except OSError, UnicodeError:  # UnicodeError: a name the system cannot even write down
            return Answer(False, "The name of the server could not be found.")
        if not addresses:
            return Answer(False, "The name of the server could not be found.")
        for found in addresses:
            if (refusal := looked_up_address_refusal(found, own_server=own)) is not None:
                return Answer(False, refusal)
        scheme = "http" if plain else "https"
        default = port == (80 if plain else 443)
        headers = {"host": host if default else f"{host}:{port}", "accept": "application/json"}
        if secret is not None:
            headers["authorization"] = f"Bearer {secret.get_secret_value()}"
        bases = []
        for address in addresses:
            at = f"[{address}]" if ":" in address else address
            bases.append(f"{scheme}://{at}{'' if default else f':{port}'}{target.base_path.rstrip('/')}")
        return Route(bases, headers, {} if plain else {"sni_hostname": host})

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport,
            timeout=self._seconds,
            follow_redirects=False,
            trust_env=False,
            verify=self._verify,
        )

    async def _call(
        self, target: Target, secret: SecretStr | None, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response | Answer:
        route = await self._route(target, secret)
        if isinstance(route, Answer):
            return route
        async with self._client() as client:
            # Every address was checked, so each may be tried in turn: a name often leads to an IPv6 address
            # first, which not every network or server answers on.
            for base in route.bases:
                try:
                    return await client.request(
                        method, base + path, headers=route.headers, extensions=route.extensions, json=body
                    )
                except httpx.ConnectError, httpx.ConnectTimeout:
                    continue
                except httpx.HTTPError:
                    return self._unreachable(target)
        return self._unreachable(target)

    async def test(self, target: Target, secret: SecretStr | None) -> Answer:
        answer = await self._call(target, secret, "GET", "/models")
        return answer if isinstance(answer, Answer) else self._meaning(answer)

    async def models(self, target: Target, secret: SecretStr | None) -> list[str] | Answer:
        """The names of the models the account offers now, as the provider lists them."""
        answer = await self._call(target, secret, "GET", "/models")
        if isinstance(answer, Answer):
            return answer
        if answer.status_code != 200:
            return self._meaning(answer)
        try:
            data = answer.json()["data"]
            return sorted({str(m["id"]) for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)})
        except ValueError, KeyError, TypeError:
            return Answer(False, "The provider's list of models could not be read.")

    async def ask(self, target: Target, secret: SecretStr | None, path: str, body: dict[str, Any]) -> Reply | Answer:
        """One small call, such as a short chat. Returns what came back, and how long it took."""
        started = time.monotonic()
        answer = await self._call(target, secret, "POST", path, body)
        if isinstance(answer, Answer):
            return answer
        took = int((time.monotonic() - started) * 1000)
        try:
            data = answer.json()
        except ValueError:
            data = None
        return Reply(answer.status_code, data if isinstance(data, dict) else {}, took)

    async def first_words(self, target: Target, secret: SecretStr | None, body: dict[str, Any]) -> Reply | Answer:
        """A short streamed chat: how long until the first words, and whether any came."""
        route = await self._route(target, secret)
        if isinstance(route, Answer):
            return route
        started = time.monotonic()
        async with self._client() as client:
            for base in route.bases:
                try:
                    async with client.stream(
                        "POST",
                        base + "/chat/completions",
                        headers=route.headers,
                        extensions=route.extensions,
                        json={**body, "stream": True},
                    ) as answer:
                        if answer.status_code != 200:
                            return Reply(answer.status_code, {}, 0)
                        async for line in answer.aiter_lines():
                            if line.startswith("data:") and '"content"' in line:
                                return Reply(200, {"streamed": True}, int((time.monotonic() - started) * 1000))
                        return Reply(200, {"streamed": False}, 0)
                except httpx.ConnectError, httpx.ConnectTimeout:
                    continue
                except httpx.HTTPError:
                    return self._unreachable(target)
        return self._unreachable(target)

    @staticmethod
    def _unreachable(target: Target) -> Answer:
        log.info("A provider test call could not reach the server", extra={"connection": target.connection_type})
        return Answer(False, "The provider could not be reached.")

    @staticmethod
    def _meaning(answer: httpx.Response) -> Answer:
        if answer.status_code == 200:
            return Answer(True, "The provider answered.")
        if answer.status_code in (401, 403):
            return Answer(False, "The provider refused the secret.")
        return Answer(False, f"The provider answered with code {answer.status_code}. Check the address.")
