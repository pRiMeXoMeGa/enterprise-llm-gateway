"""OpenAI's Responses format, for the connection types that speak it: the test model and OpenAI, and servers that
copy it, such as recent vLLM and Ollama.

An answer is passed on as the provider gave it, with its token counts checked as they are priced. A stream is a
series of events that ends with response.completed or response.incomplete; an error event or response.failed ends
it with provider_error, without the provider's words.
"""

from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import UNREADABLE, Answer, Note, Piece, Usage, count, details, error_for, sendable
from llm_gateway.errors import GatewayError

ENDS = ("response.completed", "response.incomplete")


class OpenAIResponses:
    wire = "responses"

    def __init__(self, path: str = "/responses") -> None:
        self.path = path  # after the account's base path
        self.headers: dict[str, str] = {}
        self.key_header: str | None = None

    def fit(self, sent: dict[str, Any], adjust: bool) -> tuple[dict[str, Any], list[Note]]:
        return sent, []  # the caller's own format: nothing to change

    def reader(self) -> OpenAIResponses:
        return self  # each part stands on its own

    def request(self, given: dict[str, Any], provider_model: str) -> dict[str, Any]:
        return {**given, "model": provider_model, "store": False}

    def reply(self, data: object, sent: dict[str, Any]) -> Answer:
        try:
            body = _response(data)
            if body["status"] not in ("completed", "incomplete"):
                raise ValueError("an answer that did not finish")  # failed, or still being written
            usage = usage_of(body.get("usage"))
            body = {**body, "usage": shown(usage), "store": False}
            sendable(body)
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        return Answer(body, usage, (str(body["status"]),))

    def piece(self, data: object) -> Piece:
        try:
            if not isinstance(data, dict) or not isinstance(data.get("type"), str):
                raise ValueError("an event of another shape")
            kind = data["type"]
            if kind in ("error", "response.failed"):
                raise ValueError("the provider failed")
            usage = None
            if "response" in data:
                data = {**data, "response": _response(data["response"])}
                if kind in ENDS:
                    usage = usage_of(data["response"].get("usage"))
            delta = data.get("delta") if kind.endswith(".delta") else None
            size = len(delta.encode("utf-8", "replace")) if isinstance(delta, str) else 0
            sendable(data)
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        return Piece(data, usage, size, last=kind in ENDS)

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        return error_for(status, headers)


def _response(data: object) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("object") != "response":
        raise ValueError("a response of another shape")
    if not isinstance(data.get("output"), list) or not all(isinstance(o, dict) for o in data["output"]):
        raise ValueError("no output")
    if not isinstance(data.get("status"), str):
        raise ValueError("no status")
    return data


def usage_of(given: object) -> Usage:
    """The counts that are priced. Without them there is no exact cost, so an answer without them is refused."""
    if not isinstance(given, dict):
        raise ValueError("no usage")
    done_in, done_out = count(given.get("input_tokens")), count(given.get("output_tokens"))
    cached = details(given.get("input_tokens_details"), "cached_tokens")
    reasoning = details(given.get("output_tokens_details"), "reasoning_tokens")
    if cached > done_in or reasoning > done_out:
        raise ValueError("token counts that do not add up")
    return Usage(done_in, cached, done_out, reasoning)


def shown(usage: Usage) -> dict[str, Any]:
    """The counts in the Responses format's usage shape, as they were priced."""
    return {
        "input_tokens": usage.input_tokens,
        "input_tokens_details": {"cached_tokens": usage.cached_input_tokens},
        "output_tokens": usage.output_tokens,
        "output_tokens_details": {"reasoning_tokens": usage.reasoning_tokens},
        "total_tokens": usage.input_tokens + usage.output_tokens,
    }
