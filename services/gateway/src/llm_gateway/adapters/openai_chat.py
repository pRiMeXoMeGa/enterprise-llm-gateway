"""OpenAI's Chat Completions format: the test model, OpenAI, vLLM and Ollama (connection types test_model, openai
and openai_compatible)."""

from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import FINISH_REASONS, Answer, Usage, error_for
from llm_gateway.errors import GatewayError


class OpenAIChat:
    path = "/chat/completions"

    def request(self, chat: dict[str, Any], provider_model: str) -> dict[str, Any]:
        return {**chat, "model": provider_model, "store": False}

    def reply(self, data: object) -> Answer:
        try:
            if not isinstance(data, dict):
                raise ValueError("an answer of another shape")
            choices = data["choices"]
            _need(isinstance(choices, list) and bool(choices))
            reasons = []
            for choice in choices:
                _need(isinstance(choice, dict) and isinstance(choice["message"], dict))
                reason = choice.get("finish_reason")
                reasons.append(reason if reason in FINISH_REASONS else "stop")
            usage = _usage(data.get("usage"))
        except (KeyError, TypeError, ValueError) as e:
            raise GatewayError("provider_error", message="The provider's answer could not be read.") from e
        body = {
            "id": str(data.get("id") or ""),
            "object": "chat.completion",
            "created": data.get("created") if isinstance(data.get("created"), int) else 0,
            "choices": [{**c, "finish_reason": r} for c, r in zip(choices, reasons, strict=True)],
        }
        if usage is not None:
            body["usage"] = data["usage"]
        if isinstance(data.get("system_fingerprint"), str):
            body["system_fingerprint"] = data["system_fingerprint"]
        return Answer(body, usage, tuple(reasons))

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        return error_for(status, headers)


def _need(condition: bool) -> None:
    if not condition:
        raise ValueError("an answer of another shape")


def _usage(given: object) -> Usage | None:
    if given is None:
        return None
    if not isinstance(given, dict):
        raise ValueError("usage of another shape")
    prompt, completion = int(given["prompt_tokens"]), int(given["completion_tokens"])
    cached = int((given.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    reasoning = int((given.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
    if min(prompt, completion, cached, reasoning) < 0 or cached > prompt or reasoning > completion:
        raise ValueError("token counts that do not add up")
    return Usage(prompt, cached, completion, reasoning)
