"""The one small call that tests a provider account: it lists the models, which costs nothing and uses no tokens.

Where a call may go is decided in llm_shared.provider_route, the same way as for the Gateway. A redirect is never
followed, and the answer's text is never shown or logged: some services repeat what they were sent, and that could be
the secret. The answer says only what went wrong, in plain words.
"""

import logging
import ssl
import time
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from llm_shared.provider_route import OPENAI_PATHS, SPOKEN, LookUp, Route, Target, look_up, route_to, sendable
from llm_shared.region import Region

__all__ = ["READY", "Answer", "LookUp", "ProviderCalls", "Reply", "Target", "sendable"]

log = logging.getLogger(__name__)

# Connections this release can test. Amazon Bedrock and SageMaker come in part 2 of step 1.21.
READY = frozenset(SPOKEN)
# The list of models, which costs nothing. Anthropic gives 20 to a page unless asked for more; it has fewer.
MODELS = {"anthropic": "/models?limit=1000"}


def _models_path(connection_type: str) -> str:
    return OPENAI_PATHS.get(connection_type, "") + MODELS.get(connection_type, "/models")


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
        found = await route_to(self._region, target, secret, self._look_up)
        return Answer(False, found) if isinstance(found, str) else found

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
        answer = await self._call(target, secret, "GET", _models_path(target.connection_type))
        return answer if isinstance(answer, Answer) else self._meaning(answer)

    async def models(self, target: Target, secret: SecretStr | None) -> list[str] | Answer:
        """The names of the models the account offers now, as the provider lists them. Microsoft Foundry lists the
        models it has, not the deployments made from them, so a deployment keeps the model's own name."""
        answer = await self._call(target, secret, "GET", _models_path(target.connection_type))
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
        answer = await self._call(target, secret, "POST", OPENAI_PATHS.get(target.connection_type, "") + path, body)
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
                        base + OPENAI_PATHS.get(target.connection_type, "") + "/chat/completions",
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
