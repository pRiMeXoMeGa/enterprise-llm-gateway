"""Calls to provider accounts, from the Gateway.

Where a call may go is decided in llm_shared.provider_route, exactly as in Control: only to an address the region
lists, or to our own server, after the name was looked up and every address it leads to was checked. A redirect is
never followed, and nothing is taken from the machine's proxy settings. An account's key is read from the secret
store through the Gateway's cache, and sent only over https. What a provider answers is read with a size limit and
never logged.
"""

import json
import logging
import ssl
from dataclasses import dataclass
from typing import Any

import httpx

from llm_gateway.errors import GatewayError
from llm_gateway.secrets import SecretCache
from llm_shared.provider_route import LookUp, Route, Target, look_up, route_to
from llm_shared.region import Region
from llm_shared.secret_store import SecretRef, SecretStoreDamaged

log = logging.getLogger(__name__)
LARGEST_ANSWER = 20 * 1024 * 1024  # bytes
CONNECT_SECONDS = 5.0
ANSWER_SECONDS = 60.0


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
    ) -> None:
        self._region, self._secrets, self._look_up = region, secrets, look_up
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(ANSWER_SECONDS, connect=CONNECT_SECONDS),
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

    async def post(self, account: dict[str, Any], path: str, body: dict[str, Any]) -> Sent:
        route = await self._route(account)
        # Every address was checked, so each may be tried in turn, as a name often leads to IPv6 first.
        for base in route.bases:
            try:
                async with self._client.stream(
                    "POST", base + path, headers=route.headers, extensions=route.extensions, json=body
                ) as answer:
                    return Sent(answer.status_code, dict(answer.headers), await _json(answer))
            except httpx.ConnectError, httpx.ConnectTimeout:
                continue
            except httpx.TimeoutException:
                raise GatewayError("timeout") from None
            except httpx.HTTPError as e:
                log.info("A provider call broke off", extra={"error_type": type(e).__name__})
                raise GatewayError("provider_error") from None
        raise GatewayError("provider_error", message="The provider could not be reached.")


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
