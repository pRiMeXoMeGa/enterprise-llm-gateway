"""Adapters: one for each format a provider speaks. Each translates the request, the reply, the errors, the token
counts and the finish reason, following the rules in docs/architecture/providers.md: same meaning or a clear
refusal, same token counts, same finish reasons and error codes.

A streamed reply always asks the provider for its token counts, so its cost is exact as well.

OpenAI's formats serve the test model, OpenAI, vLLM, Ollama and GPT in Microsoft Foundry; Anthropic's Messages
format serves Claude from Anthropic and from Foundry (step 1.21). An adapter never logs or passes on what a provider
wrote: its words could repeat the prompt.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from llm_gateway.errors import GatewayError


@dataclass(frozen=True)
class Usage:
    """Token counts as the Gateway keeps them: input includes what was read from the provider's cache and what was
    written to it, output includes reasoning."""

    input_tokens: int
    cached_input_tokens: int  # read from the provider's cache
    output_tokens: int
    reasoning_tokens: int
    # Counted by the Gateway from the text it passed on, when a stream ended before the provider gave its counts.
    estimated: bool = False
    cache_write_tokens: int = 0  # written to the provider's cache, which some charge more for, such as Anthropic

    def quantities(self, priced_units: set[str]) -> dict[str, Decimal]:
        """The units to price. Reasoning has a line of its own only where the price has one."""
        fresh = self.input_tokens - self.cached_input_tokens - self.cache_write_tokens
        separate = self.reasoning_tokens if "reasoning_token" in priced_units else 0
        return {
            "input_token": Decimal(fresh),
            "cached_input_token": Decimal(self.cached_input_tokens),
            "cache_write_token": Decimal(self.cache_write_tokens),
            "output_token": Decimal(self.output_tokens - separate),
            "reasoning_token": Decimal(separate),
        }

    def shown(self) -> dict[str, Any]:
        """The counts in OpenAI's usage shape, as they were priced."""
        return {
            "prompt_tokens": self.input_tokens,
            "completion_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "prompt_tokens_details": {"cached_tokens": self.cached_input_tokens},
            "completion_tokens_details": {"reasoning_tokens": self.reasoning_tokens},
        }


@dataclass(frozen=True)
class Answer:
    """A provider's reply in our format, without the gateway part. Its content is never logged or traced."""

    body: dict[str, Any]
    usage: Usage
    finish_reasons: tuple[str, ...]


@dataclass(frozen=True)
class Piece:
    """One part of a streamed reply in our format, without its usage. Its content is never logged or traced."""

    body: dict[str, Any]  # a chat.completion.chunk, or an event of the Responses format
    usage: Usage | None  # the provider's counts, in the part that has them
    text_bytes: int  # the UTF-8 bytes of the text it added, to count what was used if the stream ends early
    last: bool  # the stream ends with this part: a Responses stream has no [DONE]


type Note = tuple[str, str, object, object]  # a warning: its code, field, what was asked for and what was used


class Reader(Protocol):
    def piece(self, data: object) -> Piece:
        """One part of a streamed reply in our format. Raises provider_error when it cannot be read."""
        ...


class Adapter(Protocol):
    """Takes a request in one of our formats, the one it is listed under, and speaks `wire` to the provider."""

    wire: str  # the provider's format, as a connected model lists it in accepts_formats
    path: str  # after the account's base path, for example /chat/completions
    headers: dict[str, str]  # sent on every call, besides the key
    key_header: str | None  # where this format reads the key, when not where its connection does

    def fit(self, sent: dict[str, Any], adjust: bool) -> tuple[dict[str, Any], list[Note]]:
        """The request without what the provider cannot take, with a warning for each; or a refusal, when the
        project does not allow changes or the change would alter the answer."""
        ...

    def request(self, chat: dict[str, Any], provider_model: str) -> dict[str, Any]:
        """The body to send, in the provider's format, with provider-side storage switched off."""
        ...

    def reader(self) -> Reader:
        """What reads one stream, part by part: some formats say once what later parts rely on."""
        ...

    def reply(self, data: object, sent: dict[str, Any]) -> Answer:
        """The provider's answer to what was sent, in our format. Raises provider_error when it cannot be read."""
        ...

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        """One of our errors for a refusal of the provider. Never its words."""
        ...


UNREADABLE = "The provider's answer could not be read."


def count(value: object) -> int:
    """A token count: a whole number, not negative. True and 1.0 are not counts."""
    if type(value) is not int or value < 0:
        raise ValueError("a token count that is not a whole number")
    return value


def details(value: object, name: str) -> int:
    """A count inside a details object, which may be missing."""
    if value is None:
        return 0
    if not isinstance(value, dict):
        raise ValueError("details of another shape")
    found = value.get(name)
    return 0 if found is None else count(found)


def sendable(body: object) -> None:
    """Refuses what cannot be sent on as JSON, such as NaN or a broken character."""
    json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")


def error_for(status: int, headers: Mapping[str, str]) -> GatewayError:
    """The usual meaning of a provider's status code, as docs/architecture/gateway-internals.md lists it."""
    if status == 429:
        return GatewayError("provider_busy", retry_after=_wait(headers.get("retry-after")))
    if status == 404:
        return GatewayError("model_retired")
    if status in (400, 413, 422):  # all three say the request was not right
        return GatewayError("invalid_request", message="The provider refused the request as not valid.")
    if status == 408 or status == 504:
        return GatewayError("timeout")
    return GatewayError("provider_error")


def _wait(given: str | None) -> int:
    """Seconds to wait, as the provider said, between 1 and 60. A date or anything else means 1."""
    try:
        return min(max(int(given or "1"), 1), 60)
    except ValueError:
        return 1
