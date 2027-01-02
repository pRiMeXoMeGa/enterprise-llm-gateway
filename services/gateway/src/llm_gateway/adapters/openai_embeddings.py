"""OpenAI's embeddings format, for the test model, OpenAI, vLLM and Ollama.

An answer must hold one vector for each text, in order, each of numbers or, as asked, base64 text, with a whole
count of tokens: anything else is the provider's error.
"""

from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import UNREADABLE, Answer, Piece, Usage, count, error_for, sendable
from llm_gateway.errors import GatewayError


class OpenAIEmbeddings:
    path = "/embeddings"

    def request(self, given: dict[str, Any], provider_model: str) -> dict[str, Any]:
        return {**given, "model": provider_model}

    def reply(self, data: object, sent: dict[str, Any]) -> Answer:
        try:
            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise ValueError("an answer of another shape")
            vectors = data["data"]
            texts = 1 if isinstance(sent["input"], str) else len(sent["input"])
            if len(vectors) != texts:
                raise ValueError("not one vector for each text")
            for i, v in enumerate(vectors):
                if not isinstance(v, dict) or v.get("index") != i or not _vector(v.get("embedding")):
                    raise ValueError("a vector of another shape")
            used = data.get("usage")
            if not isinstance(used, dict):
                raise ValueError("no usage")
            tokens = count(used.get("prompt_tokens"))
            body = {
                "object": "list",
                "data": [
                    {"object": "embedding", "index": i, "embedding": v["embedding"]} for i, v in enumerate(vectors)
                ],
                "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            }
            sendable(body)
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        return Answer(body, Usage(tokens, 0, 0, 0), ())

    def piece(self, data: object) -> Piece:
        raise GatewayError("provider_error", message="Embeddings are not streamed.")

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        return error_for(status, headers)


def _vector(value: object) -> bool:
    if isinstance(value, str):
        return True  # base64, as the caller asked
    return isinstance(value, list) and all(type(x) in (int, float) for x in value)
