"""The one small call that tests a provider account: it lists the models, which costs nothing and uses no tokens.

Where a call may go is decided twice. Before: the address must be one the region lists, or our own server on the
private network. Then, just before the call: the name is looked up, and every address it leads to is checked, so a
name cannot lead to an internal system or to the cloud machine's own key service. The call then goes to exactly the
address that was checked, with the name kept for the certificate, so the name cannot change in between.

A redirect is never followed, and the answer's text is never shown or logged: some services repeat what they were
sent, and that could be the secret. The answer says only what went wrong, in plain words.
"""

import asyncio
import ipaddress
import logging
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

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


@dataclass(frozen=True)
class Answer:
    is_working: bool
    message: str


async def look_up(host: str, port: int) -> list[str]:
    """Every address the name leads to, in the order the system gives them."""
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(f[4][0]) for f in found))


def _private(host: str) -> bool:
    """Our own server inside the private network, which may be called without TLS."""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.endswith((".internal", ".local", ".localhost", ".lan", ".home.arpa"))


class ProviderCalls:
    def __init__(
        self,
        region: Region,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        look_up: LookUp = look_up,
        seconds: float = 10.0,
    ) -> None:
        self._region, self._transport, self._look_up, self._seconds = region, transport, look_up, seconds

    async def test(self, target: Target, secret: SecretStr | None) -> Answer:
        if target.connection_type not in READY:
            return Answer(False, "Connections to this provider come in a later step.")
        own = target.is_self_hosted
        if (refusal := provider_address_refusal(target.endpoint_host, own_server=own)) is not None:
            return Answer(False, refusal)
        if not provider_allowed_here(target.endpoint_host, self._region, own_server=own):
            return Answer(False, "The region does not list this address, so no call goes there.")
        host, port = split_address(target.endpoint_host)
        plain = own and _private(host)
        port = port or (80 if plain else 443)
        try:
            addresses = await self._look_up(host, port)
        except OSError:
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
        extensions = {} if plain else {"sni_hostname": host}
        async with httpx.AsyncClient(
            transport=self._transport, timeout=self._seconds, follow_redirects=False, trust_env=False
        ) as client:
            # Every address was checked, so each may be tried in turn: a name often leads to an IPv6 address
            # first, which not every network or server answers on.
            for address in addresses:
                at = f"[{address}]" if ":" in address else address
                url = f"{scheme}://{at}{'' if default else f':{port}'}{target.base_path.rstrip('/')}/models"
                try:
                    answer = await client.get(url, headers=headers, extensions=extensions)
                    break
                except httpx.ConnectError, httpx.ConnectTimeout:
                    continue
                except httpx.HTTPError:
                    return self._unreachable(target)
            else:
                return self._unreachable(target)
        return self._meaning(answer)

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
