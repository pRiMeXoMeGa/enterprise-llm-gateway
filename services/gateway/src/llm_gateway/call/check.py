"""Step 2 of a call: check the request against the model's limits, and add missing tags (tags from step 1.22).

From step 1.19, for chat:

- The body must be JSON within the size limit, in the format of the API file (chat_request.py).
- The model must exist for this organization, not be retired, and be allowed for the project and the key.
- Then the request must fit the model. A project, or the caller for one call, chooses to adjust or to refuse:
  an output limit above the model's is reduced, and a reasoning level the model lacks is lowered or removed, never
  raised. Tools and images the model cannot take are always refused, as removing them would change the meaning.
  An input clearly longer than the model takes is refused.
- Every change comes back to the caller as a warning. metadata and user are never sent on, which is a warning too.
"""

import math
from datetime import UTC, datetime
from typing import Any

from llm_gateway.call import Call
from llm_gateway.chat_request import ChatRequest, parse_chat, read_json
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings

LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")  # reasoning levels, from least to most
BYTES_PER_TOKEN = 4  # a low estimate of the input's tokens, so only a clearly too long input is refused here
MEDIA = {"image_url": "image", "input_audio": "audio", "file": "file"}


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
        if call.operation != "chat":
            return  # the responses format and embeddings come in step 1.20
        if call.read_body is not None:
            await call.read_body()
        if call.too_large:
            raise GatewayError("request_too_large")
        data = read_json(call.body)
        if not isinstance(data, dict):
            raise GatewayError("invalid_request", message="The body must be a JSON object.")
        request = parse_chat(data)
        call.request = request
        if call.run_id_header:  # an empty one counts as none, as in the body
            if len(call.run_id_header) > 200:
                raise GatewayError(
                    "invalid_request", message="A run ID has at most 200 letters.", param="Gateway-Run-Id"
                )
            call.run_id = call.run_id_header
        if request.gateway and request.gateway.run_id:
            call.run_id = request.gateway.run_id
        if request.stream_options is not None and not request.stream:
            raise GatewayError(
                "invalid_request", message="stream_options is only for a streamed reply.", param="stream_options"
            )
        assert call.caller is not None
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        model = _model(snapshot, call, request.model)
        call.model = model
        project: dict[str, Any] = next(
            (p for p in snapshot.get("projects", []) if p["id"] == str(call.caller.project_id)), {}
        )
        adjust = ((request.gateway and request.gateway.on_mismatch) or project.get("on_mismatch")) == "adjust"
        call.sent = _fitted(call, request, data, model, project, adjust)


def _model(snapshot: dict[str, Any], call: Call, name: str) -> dict[str, Any]:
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
    chat = [m for m in current if m["kind"] == "chat"]
    if not chat:
        raise GatewayError(
            "invalid_request", message="This model does not write answers in this format.", param="model"
        )
    served = {d["model_id"] for d in snapshot.get("deployments", [])}
    found: dict[str, Any] = next((m for m in chat if m["id"] in served), chat[0])
    return found


def _fitted(
    call: Call,
    request: ChatRequest,
    data: dict[str, Any],
    model: dict[str, Any],
    project: dict[str, Any],
    adjust: bool,
) -> dict[str, Any]:
    """What goes to the model: the request as sent, fitted to the model, without anything of ours."""
    sent = {k: v for k, v in data.items() if k not in ("gateway", "metadata", "user", "store")}
    for field in ("metadata", "user"):
        if field in data:
            call.warnings.append(warning("value_removed", field))

    def mismatch(field: str) -> GatewayError:
        return GatewayError("model_mismatch", param=field)

    if request.stream and not model["supports_streaming"]:
        raise mismatch("stream")  # never adjusted: a caller who asked for parts cannot read one answer
    if request.tools and not model["supports_tools"]:
        raise mismatch("tools")
    media = set(model["input_media"])
    for message in request.messages:
        if isinstance(message.content, list):
            for part in message.content:
                kind = MEDIA.get(str(part.get("type"))) if isinstance(part, dict) else None
                if kind is not None and kind not in media:
                    raise mismatch("messages")
    try:
        size = _text_bytes(data["messages"])
    except RecursionError:
        raise GatewayError("invalid_request", message="The messages are nested too deeply.", param="messages") from None
    call.input_estimate = tokens_in(size)
    if model["context_tokens"] and call.input_estimate > model["context_tokens"]:
        raise GatewayError("context_too_long", param="messages")

    # Reasoning: lowered to the nearest level the model has, or removed, never raised.
    if (effort := request.reasoning_effort) is not None:
        levels = model.get("reasoning_levels") or []
        if effort not in levels:
            if not adjust:
                raise mismatch("reasoning_effort")
            if not levels:
                del sent["reasoning_effort"]
                call.warnings.append(warning("value_removed", "reasoning_effort", effort))
            else:
                rank = LEVELS.index(effort) if effort in LEVELS else -1
                lower = [x for x in levels if x in LEVELS and LEVELS.index(x) < rank]
                if not lower:
                    raise mismatch("reasoning_effort")
                chosen = max(lower, key=LEVELS.index)
                sent["reasoning_effort"] = chosen
                call.warnings.append(warning("value_replaced", "reasoning_effort", effort, chosen))
    # The output limit: the caller's own, at most the model's, under each of its two names; without one, the
    # project's, at most the model's.
    most = model["max_output_tokens"]
    given = {"max_completion_tokens": request.max_completion_tokens, "max_tokens": request.max_tokens}
    for field, asked in given.items():
        if asked is not None and most is not None and asked > most:
            if not adjust:
                raise mismatch(field)
            sent[field] = most
            call.warnings.append(warning("value_reduced", field, asked, most))
    if all(v is None for v in given.values()) and (standard := project.get("default_max_output_tokens")) is not None:
        used = min(standard, most) if most is not None else standard
        sent["max_completion_tokens"] = used
        call.warnings.append(warning("value_replaced", "max_completion_tokens", None, used))
    return sent


def tokens_in(text_bytes: int) -> int:
    """About how many tokens a text of this many UTF-8 bytes has: a low estimate, of about 4 bytes a token."""
    return math.ceil(text_bytes / BYTES_PER_TOKEN)


def _text_bytes(value: object) -> int:
    """The bytes of the text in the messages, as written in UTF-8. Pictures, sound and files are left out: a provider
    counts them in its own way, far below their size."""
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, dict):
        if isinstance(value.get("type"), str) and value["type"] in MEDIA:
            return 0
        return sum(_text_bytes(v) for v in value.values())
    if isinstance(value, list):
        return sum(_text_bytes(v) for v in value)
    return 0


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
