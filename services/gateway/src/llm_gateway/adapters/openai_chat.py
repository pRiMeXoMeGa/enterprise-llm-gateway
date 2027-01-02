"""OpenAI's Chat Completions format: the test model, OpenAI, vLLM and Ollama (connection types test_model, openai
and openai_compatible)."""

import json
from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import Answer, Piece, Usage, error_for
from llm_gateway.errors import GatewayError

UNREADABLE = "The provider's answer could not be read."


class OpenAIChat:
    path = "/chat/completions"

    def request(self, chat: dict[str, Any], provider_model: str) -> dict[str, Any]:
        sent = {**chat, "model": provider_model, "store": False}
        if chat.get("stream"):
            sent["stream_options"] = {**(chat.get("stream_options") or {}), "include_usage": True}
        return sent

    def reply(self, data: object) -> Answer:
        """The answer in our format. Its token counts must be whole numbers that add up, as they are priced, and
        it must be sendable on as JSON: anything else is the provider's error, which is not tried again."""
        try:
            if not isinstance(data, dict):
                raise ValueError("an answer of another shape")
            choices = data["choices"]
            if not (isinstance(choices, list) and choices):
                raise ValueError("no choices")
            for choice in choices:
                if not (isinstance(choice, dict) and isinstance(choice.get("message"), dict)):
                    raise ValueError("a choice of another shape")
            usage = _usage(data.get("usage"))
            body = {
                "id": data["id"] if isinstance(data.get("id"), str) else "",
                "object": "chat.completion",
                "created": data["created"] if type(data.get("created")) is int else 0,
                # The same format, so a finish reason keeps its meaning: it is passed on as the provider said it.
                "choices": choices,
                "usage": usage.shown(),
            }
            if isinstance(data.get("system_fingerprint"), str):
                body["system_fingerprint"] = data["system_fingerprint"]
            json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        return Answer(body, usage, tuple(str(c.get("finish_reason")) for c in choices))

    def piece(self, data: object) -> Piece:
        """A chat.completion.chunk, checked as an answer is. A part that says the provider failed ends the stream
        with provider_error, without its words."""
        try:
            if not isinstance(data, dict) or "error" in data:
                raise ValueError("a part of another shape")
            choices = data.get("choices", [])
            if not isinstance(choices, list):
                raise ValueError("no choices")
            size = 0
            for choice in choices:
                if not isinstance(choice, dict) or not isinstance(choice.get("delta", {}), dict):
                    raise ValueError("a choice of another shape")
                size += _delta_bytes(choice.get("delta", {}))
            usage = None if data.get("usage") is None else _usage(data["usage"])
            body = {
                "id": data["id"] if isinstance(data.get("id"), str) else "",
                "object": "chat.completion.chunk",
                "created": data["created"] if type(data.get("created")) is int else 0,
                "choices": choices,
            }
            if isinstance(data.get("system_fingerprint"), str):
                body["system_fingerprint"] = data["system_fingerprint"]
            json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        finished = any(c.get("finish_reason") is not None for c in choices)
        return Piece(body, usage, finished, size)

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        return error_for(status, headers)


def _delta_bytes(delta: dict[str, Any]) -> int:
    """The bytes of text a part added: its words, a refusal, reasoning shown, and tool calls with their arguments."""
    texts = [delta.get(k) for k in ("content", "refusal", "reasoning_content", "reasoning")]
    for tool in delta.get("tool_calls") or []:
        function = tool.get("function") if isinstance(tool, dict) else None
        if isinstance(function, dict):
            texts += [function.get("name"), function.get("arguments")]
    return sum(len(t.encode("utf-8", "replace")) for t in texts if isinstance(t, str))


def _count(value: object) -> int:
    """A token count: a whole number, not negative. True and 1.0 are not counts."""
    if type(value) is not int or value < 0:
        raise ValueError("a token count that is not a whole number")
    return value


def _details(value: object, name: str) -> int:
    if value is None:
        return 0
    if not isinstance(value, dict):
        raise ValueError("details of another shape")
    found = value.get(name)
    return 0 if found is None else _count(found)


def _usage(given: object) -> Usage:
    """The counts that are priced. Without them there is no exact cost, so an answer without them is refused."""
    if not isinstance(given, dict):
        raise ValueError("no usage")
    prompt, completion = _count(given.get("prompt_tokens")), _count(given.get("completion_tokens"))
    cached = _details(given.get("prompt_tokens_details"), "cached_tokens")
    reasoning = _details(given.get("completion_tokens_details"), "reasoning_tokens")
    if cached > prompt or reasoning > completion:
        raise ValueError("token counts that do not add up")
    return Usage(prompt, cached, completion, reasoning)
