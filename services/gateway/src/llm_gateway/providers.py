"""Calls to provider accounts, from the Gateway.

Where a call may go is decided in llm_shared.provider_route, exactly as in Control: only to an address the region
lists, or to our own server, after the name was looked up and every address it leads to was checked. A redirect is
never followed, and nothing is taken from the machine's proxy settings. An account's key is read from the secret
store through the Gateway's cache, and sent only over https. What a provider answers is read with a size limit and
never logged.

Every wait has an end, on the event loop's clock: a normal answer by its deadline, and each part of a stream by the
end of the silence allowed after the last one, never after the end of the whole request. Leaving a wait closes
the connection, which tells the provider to stop.
"""

import asyncio
import json
import logging
import ssl
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx

from llm_gateway.errors import GatewayError
from llm_gateway.limits import START, TimeLimits
from llm_gateway.secrets import SecretCache
from llm_shared.provider_route import KEY_HEADERS, LookUp, Route, Target, look_up, route_to
from llm_shared.region import Region
from llm_shared.secret_store import SecretRef, SecretStoreDamaged

log = logging.getLogger(__name__)
LARGEST_ANSWER = 20 * 1024 * 1024  # bytes, of an answer or of a whole stream
BROKE_OFF = "The provider's answer broke off."


@dataclass(frozen=True)
class Sent:
    """What came back: the status, the headers the adapter may read, and the body as JSON (None if it was not)."""

    status: int
    headers: dict[str, str]
    data: object


class Providers:
    def __init__(
        self,
        region: Region,
        secrets: SecretCache,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        look_up: LookUp = look_up,
        verify: ssl.SSLContext | bool = True,
        limits: TimeLimits = START,
    ) -> None:
        self._region, self._secrets, self._look_up = region, secrets, look_up
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(None, connect=limits.connect),  # the other waits end by their deadlines
            follow_redirects=False,
            trust_env=False,
            verify=verify,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _route(self, account: dict[str, Any]) -> Route:
        target = Target(
            account["connection_type"],
            account["endpoint_host"],
            account["base_path"] or "",
            bool(account["is_self_hosted"]),
            bool(account["plain_http"]),
        )
        secret = None
        if account.get("vault_ref"):
            try:
                secret = self._secrets.get(SecretRef.parse(account["vault_ref"]))
            except (LookupError, ValueError, OSError, SecretStoreDamaged) as e:
                log.warning(
                    "The secret of a provider account could not be read", extra={"error_type": type(e).__name__}
                )
                raise GatewayError("no_healthy_route") from None
        found = await route_to(self._region, target, secret, self._look_up)
        if isinstance(found, str):
            # A setting that points outside the region, or a name that leads where calls may not go: no call.
            log.warning("A call to a provider account was refused before it was sent", extra={"account": account["id"]})
            raise GatewayError("no_healthy_route")
        return found

    async def post(
        self, account: dict[str, Any], path: str, body: dict[str, Any], by: float, speaks: Speaks | None = None
    ) -> Sent:
        """A normal answer, read whole by `by`, looking up the provider's address included. `speaks` is the format:
        its own headers, such as the version of Anthropic's API, and where it reads the key."""
        try:
            async with asyncio.timeout_at(by):
                route = _speaking(await self._route(account), account["connection_type"], speaks)
                async with self._connect(route, path, body) as answer:
                    return Sent(answer.status_code, dict(answer.headers), await _json(answer))
        except TimeoutError:
            raise GatewayError("timeout") from None
        except httpx.HTTPError as e:
            raise _broken(e) from None

    async def open(
        self, account: dict[str, Any], path: str, body: dict[str, Any], by: float, speaks: Speaks | None = None
    ) -> Sent | Events:
        """A streamed answer, opened by `by`: its events, or what came back instead of a stream."""
        stack = AsyncExitStack()
        try:
            async with asyncio.timeout_at(by):
                route = _speaking(await self._route(account), account["connection_type"], speaks)
                answer = await stack.enter_async_context(self._connect(route, path, body))
                if answer.status_code != 200:
                    async with stack:
                        return Sent(answer.status_code, dict(answer.headers), await _json(answer))
        except TimeoutError:
            await stack.aclose()
            raise GatewayError("timeout") from None
        except httpx.HTTPError as e:
            await stack.aclose()
            raise _broken(e) from None
        except BaseException:
            await stack.aclose()
            raise
        return Events(answer, stack)

    def _connect(self, route: Route, path: str, body: dict[str, Any]) -> _Connection:
        return _Connection(self._client, route, path, body)


class Speaks(Protocol):
    headers: dict[str, str]
    key_header: str | None


def _speaking(route: Route, connection_type: str, speaks: Speaks | None) -> Route:
    """The route with the format's own headers, and the key where the format reads it. Claude on Microsoft Foundry
    reads it where Anthropic does, while GPT on the same resource reads it where Azure does."""
    if speaks is None:
        return route
    headers = {**speaks.headers, **route.headers}
    found = KEY_HEADERS.get(connection_type, "authorization")
    if speaks.key_header is not None and speaks.key_header != found and found in headers:
        given = headers.pop(found)
        headers[speaks.key_header] = given.removeprefix("Bearer ") if found == "authorization" else given
    return replace(route, headers=headers)


class _Connection:
    """The answer from the first of the route's addresses that can be reached. Every address was checked, so each may
    be tried in turn, as a name often leads to IPv6 first."""

    def __init__(self, client: httpx.AsyncClient, route: Route, path: str, body: dict[str, Any]) -> None:
        self._client, self._route, self._path, self._body = client, route, path, body
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> httpx.Response:
        for base in self._route.bases:
            try:
                return await self._stack.enter_async_context(
                    self._client.stream(
                        "POST",
                        base + self._path,
                        headers=self._route.headers,
                        extensions=self._route.extensions,
                        json=self._body,
                    )
                )
            except httpx.ConnectError, httpx.ConnectTimeout:
                continue
        raise GatewayError("provider_error", message="The provider could not be reached.")

    async def __aexit__(self, *_: object) -> None:
        await self._stack.aclose()


class Events:
    """The server-sent events of a streamed answer. Only data counts as a part: comments keep no stream alive."""

    def __init__(self, answer: httpx.Response, stack: AsyncExitStack) -> None:
        self._stack, self._bytes = stack, answer.aiter_bytes()
        self._kept, self._read, self._over = bytearray(), 0, False

    async def next(self, by: float) -> object | None:
        """The next part as JSON, or None after [DONE]. Raises timeout when none comes by `by`, and provider_error
        when the stream breaks, is cut off, or is not JSON."""
        if self._over:
            return None
        try:
            async with asyncio.timeout_at(by):
                data = await self._event()
        except TimeoutError:
            raise GatewayError("timeout") from None
        except httpx.HTTPError as e:
            raise _broken(e) from None
        if data == b"[DONE]":
            self._over = True
            return None
        try:
            found: object = json.loads(data)
            return found
        except ValueError, RecursionError:
            raise GatewayError("provider_error", message=BROKE_OFF) from None

    async def _event(self) -> bytes:
        lines: list[bytes] = []
        while True:
            while b"\n" not in self._kept:
                chunk = await anext(self._bytes, None)
                if chunk is None:
                    raise GatewayError("provider_error", message=BROKE_OFF)  # ended without [DONE]
                self._read += len(chunk)
                if self._read > LARGEST_ANSWER:
                    raise GatewayError("provider_error", message="The provider's answer was too large.")
                self._kept += chunk
            end = self._kept.index(b"\n")
            line, self._kept = bytes(self._kept[:end]).rstrip(b"\r"), self._kept[end + 1 :]
            if not line:
                if lines:
                    return b"\n".join(lines)
            elif line.startswith(b"data:"):
                lines.append(line[5:].removeprefix(b" "))

    async def aclose(self) -> None:
        """Closes the connection, which stops the model. Protected, so a cancellation cannot leave it half closed."""
        await asyncio.shield(self._stack.aclose())


def _broken(error: httpx.HTTPError) -> GatewayError:
    if isinstance(error, httpx.TimeoutException):
        return GatewayError("timeout")
    log.info("A provider call broke off", extra={"error_type": type(error).__name__})
    return GatewayError("provider_error", message=BROKE_OFF)


async def _json(answer: httpx.Response) -> object:
    """The body as JSON, read up to the size limit. Anything else is None, so the adapter refuses it."""
    kept = bytearray()
    async for chunk in answer.aiter_bytes():
        kept += chunk
        if len(kept) > LARGEST_ANSWER:
            raise GatewayError("provider_error", message="The provider's answer was too large.")
    try:
        return json.loads(kept)
    except ValueError, RecursionError:
        return None
