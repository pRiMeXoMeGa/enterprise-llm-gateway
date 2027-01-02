"""Where a call to a provider account may go: the one place both Control and the Gateway decide it.

It is decided twice. Before: the address must be one the region lists, or our own server on the private network.
Then, just before the call: the name is looked up, and every address it leads to is checked, so a name cannot lead
to an internal system or to the cloud machine's own key service. The call then goes to exactly the address that was
checked, with the name kept for the certificate, so the name cannot change in between.

A key never travels without encryption: plain http is only for our own server without a key.
"""

import asyncio
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

from llm_shared.region import (
    Region,
    looked_up_address_refusal,
    provider_address_refusal,
    provider_allowed_here,
    split_address,
)

type LookUp = Callable[[str, int], Awaitable[list[str]]]

ANTHROPIC_VERSION = "2026-10-21"  # the version of Anthropic's API that every call to Claude asks for
# The header each provider reads a key from. The others read it as a bearer token, as OpenAI does.
KEY_HEADERS = {"anthropic": "x-api-key", "azure_foundry": "api-key"}
# Headers a provider needs on every call, including Control's test of an account.
FIXED_HEADERS = {"anthropic": {"anthropic-version": ANTHROPIC_VERSION}}
OPENAI_FORMATS = frozenset({"chat_completions", "responses", "embeddings"})
# The provider formats each connection can speak, as a connected model lists them in accepts_formats.
SPOKEN: dict[str, frozenset[str]] = {
    "test_model": OPENAI_FORMATS,
    "openai": OPENAI_FORMATS,
    "openai_compatible": OPENAI_FORMATS,
    "anthropic": frozenset({"messages"}),
    "azure_foundry": OPENAI_FORMATS | {"messages"},  # GPT in OpenAI's formats, Claude in Anthropic's
}
# Where OpenAI's formats are, after the account's base path: Microsoft Foundry keeps each maker's under its own.
OPENAI_PATHS = {"azure_foundry": "/openai/v1"}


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


async def look_up(host: str, port: int) -> list[str]:
    """Every address the name leads to, in the order the system gives them."""
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(f[4][0]) for f in found))


def sendable(secret: SecretStr) -> bool:
    """A secret that fits in a header: printable ASCII only. Anything else is refused before it is used, because
    the error an HTTP library raises for it names a character of the secret."""
    text = secret.get_secret_value()
    return text.isascii() and text.isprintable() and " " not in text


async def route_to(region: Region, target: Target, secret: SecretStr | None, look_up: LookUp = look_up) -> Route | str:
    """Where exactly a call may go, after every check, or why it may not go anywhere, in plain words."""
    own = target.is_self_hosted
    if (refusal := provider_address_refusal(target.endpoint_host, own_server=own)) is not None:
        return refusal
    if not provider_allowed_here(target.endpoint_host, region, own_server=own):
        return "The region does not list this address, so no call goes there."
    if secret is not None and not sendable(secret):
        return "The secret has characters a provider cannot accept."
    plain = own and target.plain_http
    if plain and secret is not None:
        return "A secret is never sent without encryption. Use an https address."
    host, port = split_address(target.endpoint_host)
    port = port or (80 if plain else 443)
    try:
        addresses = await look_up(host, port)
    except OSError, UnicodeError:  # UnicodeError: a name the system cannot even write down
        return "The name of the server could not be found."
    if not addresses:
        return "The name of the server could not be found."
    for found in addresses:
        if (refusal := looked_up_address_refusal(found, own_server=own)) is not None:
            return refusal
    scheme = "http" if plain else "https"
    default = port == (80 if plain else 443)
    headers = {"host": host if default else f"{host}:{port}", "accept": "application/json"}
    headers.update(FIXED_HEADERS.get(target.connection_type, {}))
    if secret is not None:
        name = KEY_HEADERS.get(target.connection_type)
        headers[name or "authorization"] = secret.get_secret_value() if name else f"Bearer {secret.get_secret_value()}"
    bases = []
    for address in addresses:
        at = f"[{address}]" if ":" in address else address
        bases.append(f"{scheme}://{at}{'' if default else f':{port}'}{target.base_path.rstrip('/')}")
    return Route(bases, headers, {} if plain else {"sni_hostname": host})
