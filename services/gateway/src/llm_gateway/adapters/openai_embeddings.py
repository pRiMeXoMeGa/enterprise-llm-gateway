"""OpenAI's embeddings format, for the test model, OpenAI, vLLM and Ollama.

An answer must hold one vector for each input, in order, as asked for: numbers of the size asked for, or base64
text, with a whole count of tokens. Anything else is the provider's error.
"""

from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import UNREADABLE, Answer, Note, Piece, Usage, count, error_for, sendable
from llm_gateway.chat_request import many_inputs
from llm_gateway.errors import GatewayError


class OpenAIEmbeddings:
    wire = "embeddings"

    def __init__(self, path: str = "/embeddings") -> None:
        self.path = path  # after the account's base path
        self.headers: dict[str, str] = {}
        self.key_header: str | None = None

    def fit(self, sent: dict[str, Any], adjust: bool) -> tuple[dict[str, Any], list[Note]]:
        return sent, []  # the caller's own format: nothing to change

    def reader(self) -> OpenAIEmbeddings:
        return self  # each part stands on its own

    def request(self, given: dict[str, Any], provider_model: str) -> dict[str, Any]:
        return {**given, "model": provider_model}

    def reply(self, data: object, sent: dict[str, Any]) -> Answer:
        try:
            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise ValueError("an answer of another shape")
            vectors = data["data"]
            given = sent["input"]
            texts = len(given) if many_inputs(given) else 1
            asked = sent.get("encoding_format") or "float"
            size = sent.get("dimensions")
            if len(vectors) != texts:
                raise ValueError("not one vector for each text")
            for i, v in enumerate(vectors):
                if not isinstance(v, dict) or v.get("index") != i or not _vector(v.get("embedding"), asked, size):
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


def _vector(value: object, asked: str, size: object) -> bool:
    """A vector as asked for: base64 text, or numbers, of the size asked for if one was."""
    if asked == "base64":
        return isinstance(value, str) and bool(value)
    numbers = isinstance(value, list) and bool(value) and all(type(x) in (int, float) for x in value)
    return numbers and (size is None or len(value) == size)  # type: ignore[arg-type]
