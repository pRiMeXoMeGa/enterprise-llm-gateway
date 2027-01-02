"""Step 2 of a call: check the request against the model's limits, and add missing tags (tags from step 1.22).

From step 1.19 for chat, and from step 1.20 for the Responses format and embeddings:

- The body must be JSON within the size limit, in the format of the API file (chat_request.py).
- The model must exist for this organization, not be retired, be of the kind the operation needs, and be allowed
  for the project and the key.
- Then a request of either chat format must fit the model, by the same rules; a Shape says where each format keeps
  its text, media, output limit and reasoning level. A project, or the caller for one call, chooses to adjust or to
  refuse: an output limit above the model's is reduced, and a reasoning level the model lacks is lowered or removed,
  never raised. Tools and images the model cannot take are always refused, as removing them would change the
  meaning. An input clearly longer than the model takes is refused.
- Every change comes back to the caller as a warning. metadata and user are never sent on, which is a warning too.
- Embeddings: one text or up to 2,048, each within the model's length, and a fallback only to a model of the same
  vector space, because mixed vectors damage a search index.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from llm_gateway.call import Call
from llm_gateway.chat_request import ChatRequest, EmbeddingRequest, Request, ResponseRequest, parse, read_json
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings

LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")  # reasoning levels, from least to most
BYTES_PER_TOKEN = 4  # a low estimate of the input's tokens, so only a clearly too long input is refused here
MOST_TEXTS = 2048  # in one request for embeddings, as OpenAI allows


@dataclass(frozen=True)
class Shape:
    """Where a chat format keeps what the checks look at."""

    text: tuple[str, ...]  # the fields that hold the input; the first is named when it is refused
    media: dict[str, str]  # the type of a part, and the kind of media it is
    limits: tuple[str, ...]  # the names of the output limit; the project's own goes into the first
    reasoning: tuple[str, ...]  # the path to the reasoning level


SHAPES = {
    "chat": Shape(
        ("messages",),
        {"image_url": "image", "input_audio": "audio", "file": "file"},
        ("max_completion_tokens", "max_tokens"),
        ("reasoning_effort",),
    ),
    "responses": Shape(
        ("input", "instructions"),
        {"input_image": "image", "input_audio": "audio", "input_file": "file"},
        ("max_output_tokens",),
        ("reasoning", "effort"),
    ),
}
KINDS = {"chat": "chat", "responses": "chat", "embeddings": "embedding"}  # the kind of model each one needs


def warning(code: str, field: str, asked_for: object = None, used: object = None) -> dict[str, str | None]:
    return {
        "code": code,
        "field": field,
        "asked_for": None if asked_for is None else str(asked_for),
        "used": None if used is None else str(used),
    }


class Checker:
    def __init__(self, published: PublishedSettings) -> None:
        self._published = published

    async def run(self, call: Call) -> None:
        if call.operation not in KINDS:
            return
        if call.read_body is not None:
            await call.read_body()
        if call.too_large:
            raise GatewayError("request_too_large")
        data = read_json(call.body)
        if not isinstance(data, dict):
            raise GatewayError("invalid_request", message="The body must be a JSON object.")
        request = _parsed(call.operation, data)
        call.request = request
        if call.run_id_header:  # an empty one counts as none, as in the body
            if len(call.run_id_header) > 200:
                raise GatewayError(
                    "invalid_request", message="A run ID has at most 200 letters.", param="Gateway-Run-Id"
                )
            call.run_id = call.run_id_header
        options = getattr(request, "gateway", None)
        if options and options.run_id:
            call.run_id = options.run_id
        if data.get("stream_options") is not None and data.get("stream") is not True:
            raise GatewayError(
                "invalid_request", message="stream_options is only for a streamed reply.", param="stream_options"
            )
        assert call.caller is not None
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        model = _model(snapshot, call, data["model"], KINDS[call.operation])
        call.model = model
        if isinstance(request, EmbeddingRequest):
            call.sent = _embeddings(call, request, data, model, snapshot)
            return
        project: dict[str, Any] = next(
            (p for p in snapshot.get("projects", []) if p["id"] == str(call.caller.project_id)), {}
        )
        adjust = ((options and options.on_mismatch) or project.get("on_mismatch")) == "adjust"
        call.sent = _fitted(call, SHAPES[call.operation], data, model, project, adjust)


def _parsed(operation: str, data: dict[str, Any]) -> Request:
    if operation == "chat":
        return parse(ChatRequest, data)
    if operation == "responses":
        return parse(ResponseRequest, data)
    return parse(EmbeddingRequest, data)


def _model(snapshot: dict[str, Any], call: Call, name: str, kind: str) -> dict[str, Any]:
    """The model by its name, as the list of models shows it. Two providers may have a model of the same name, so
    the one chosen is one the caller may use and that is served here, as listModels chooses it."""
    assert call.caller is not None
    named = [m for m in snapshot.get("models", []) if m["name"] == name]
    if not named:
        raise GatewayError("model_not_found", param="model")
    now = datetime.now(UTC)
    allowed_ids = {
        m["model_id"]
        for m in snapshot.get("project_models", [])
        if m["project_id"] == str(call.caller.project_id)
        and (m["expires_at"] is None or datetime.fromisoformat(m["expires_at"]) > now)
    }
    if call.caller.model_ids is not None:
        allowed_ids &= {str(m) for m in call.caller.model_ids}
    allowed = [m for m in named if m["id"] in allowed_ids]
    if not allowed:
        raise GatewayError("model_not_allowed", param="model")
    current = [m for m in allowed if m["lifecycle"] != "retired"]
    if not current:
        raise GatewayError("model_retired", param="model")
    chat = [m for m in current if m["kind"] == kind]
    if not chat:
        words = "write answers" if kind == "chat" else "make embeddings"
        raise GatewayError("invalid_request", message=f"This model does not {words}.", param="model")
    served = {d["model_id"] for d in snapshot.get("deployments", [])}
    found: dict[str, Any] = next((m for m in chat if m["id"] in served), chat[0])
    return found


def _fitted(
    call: Call, shape: Shape, data: dict[str, Any], model: dict[str, Any], project: dict[str, Any], adjust: bool
) -> dict[str, Any]:
    """What goes to the model: the request as sent, fitted to the model, without anything of ours."""
    sent = {k: v for k, v in data.items() if k not in ("gateway", "metadata", "user", "store")}
    for field in ("metadata", "user"):
        if field in data:
            call.warnings.append(warning("value_removed", field))
    where = shape.text[0]

    def mismatch(field: str) -> GatewayError:
        return GatewayError("model_mismatch", param=field)

    if data.get("stream") is True and not model["supports_streaming"]:
        raise mismatch("stream")  # never adjusted: a caller who asked for parts cannot read one answer
    if data.get("tools") and not model["supports_tools"]:
        raise mismatch("tools")
    media = set(model["input_media"])
    given_input = [data.get(f) for f in shape.text]
    try:
        kinds, size = _media(shape, given_input), _text_bytes(shape, given_input)
    except RecursionError:
        raise GatewayError("invalid_request", message="The input is nested too deeply.", param=where) from None
    if any(kind not in media for kind in kinds):
        raise mismatch(where)
    call.input_estimate = tokens_in(size)
    if model["context_tokens"] and call.input_estimate > model["context_tokens"]:
        raise GatewayError("context_too_long", param=where)

    # Reasoning: lowered to the nearest level the model has, or removed, never raised.
    name = ".".join(shape.reasoning)
    holder = _holder(sent, shape.reasoning)
    if holder is not None and (effort := holder.get(shape.reasoning[-1])) is not None:
        levels = model.get("reasoning_levels") or []
        if effort not in levels:
            if not adjust:
                raise mismatch(name)
            if not levels:
                del holder[shape.reasoning[-1]]
                call.warnings.append(warning("value_removed", name, effort))
            else:
                rank = LEVELS.index(effort) if effort in LEVELS else -1
                lower = [x for x in levels if x in LEVELS and LEVELS.index(x) < rank]
                if not lower:
                    raise mismatch(name)
                chosen = max(lower, key=LEVELS.index)
                holder[shape.reasoning[-1]] = chosen
                call.warnings.append(warning("value_replaced", name, effort, chosen))
    # The output limit: the caller's own, at most the model's, under each of its names; without one, the
    # project's, at most the model's.
    most = model["max_output_tokens"]
    given = {field: data.get(field) for field in shape.limits}
    for field, asked in given.items():
        if asked is not None and most is not None and asked > most:
            if not adjust:
                raise mismatch(field)
            sent[field] = most
            call.warnings.append(warning("value_reduced", field, asked, most))
    if all(v is None for v in given.values()) and (standard := project.get("default_max_output_tokens")) is not None:
        used = min(standard, most) if most is not None else standard
        sent[shape.limits[0]] = used
        call.warnings.append(warning("value_replaced", shape.limits[0], None, used))
    return sent


def _holder(sent: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any] | None:
    """The object that holds the last field of the path, copied so the caller's request is not changed."""
    holder = sent
    for key in path[:-1]:
        inner = holder.get(key)
        if not isinstance(inner, dict):
            return None
        holder[key] = holder = dict(inner)
    return holder


def _embeddings(
    call: Call, request: EmbeddingRequest, data: dict[str, Any], model: dict[str, Any], snapshot: dict[str, Any]
) -> dict[str, Any]:
    texts: list[Any] = list(request.input) if _many(request.input) else [request.input]
    if not 1 <= len(texts) <= MOST_TEXTS:
        raise GatewayError("invalid_request", message=f"Send from 1 to {MOST_TEXTS} texts at once.", param="input")
    sizes = [tokens_in(len(t.encode("utf-8"))) if isinstance(t, str) else len(t) for t in texts]
    if model["context_tokens"] and max(sizes) > model["context_tokens"]:
        raise GatewayError("context_too_long", param="input")
    call.input_estimate = sum(sizes)
    fallback = request.gateway.fallback if request.gateway else None
    for name in fallback or []:
        others = [m for m in snapshot.get("models", []) if m["name"] == name]
        if any(m["kind"] != "embedding" or m["vector_space"] != model["vector_space"] for m in others):
            raise GatewayError(
                "model_mismatch",
                message="A fallback for embeddings must use the same vector space.",
                param="gateway.fallback",
            )
    if "user" in data:
        call.warnings.append(warning("value_removed", "user"))
    return {k: v for k, v in data.items() if k not in ("gateway", "user")}


def _many(given: object) -> bool:
    """Whether the input is a list of inputs, not one text or one list of tokens."""
    return isinstance(given, list) and not (given and isinstance(given[0], int))


def tokens_in(text_bytes: int) -> int:
    """About how many tokens a text of this many UTF-8 bytes has: a low estimate, of about 4 bytes a token."""
    return math.ceil(text_bytes / BYTES_PER_TOKEN)


def _text_bytes(shape: Shape, value: object) -> int:
    """The bytes of the text in the input, as written in UTF-8. Pictures, sound and files are left out: a provider
    counts them in its own way, far below their size."""
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, dict):
        if isinstance(value.get("type"), str) and value["type"] in shape.media:
            return 0
        return sum(_text_bytes(shape, v) for v in value.values())
    if isinstance(value, list):
        return sum(_text_bytes(shape, v) for v in value)
    return 0


def _media(shape: Shape, value: object) -> set[str]:
    """The kinds of media in the input: the types of its parts, wherever they are."""
    if isinstance(value, dict):
        kind = value.get("type")
        found = {shape.media[kind]} if isinstance(kind, str) and kind in shape.media else set()
        return found.union(*(_media(shape, v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_media(shape, v) for v in value))
    return set()


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
