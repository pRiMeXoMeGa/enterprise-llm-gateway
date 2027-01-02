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

import json
import math
from datetime import UTC, datetime
from typing import Any

from llm_gateway.call import Call
from llm_gateway.chat_request import ChatRequest, parse_chat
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
        if call.too_large:
            raise GatewayError("request_too_large")
        try:
            data = json.loads(call.body)
        except ValueError:
            raise GatewayError("invalid_request", message="The body is not valid JSON.") from None
        request = parse_chat(data)
        call.request = request
        if request.gateway and request.gateway.run_id:
            call.run_id = request.gateway.run_id
        if request.stream:
            raise GatewayError(
                "unsupported_field", message="Streaming comes in the next part of this step.", param="stream"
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
    """The model by its name, if this organization has it and the caller may use it."""
    assert call.caller is not None
    model = next((m for m in snapshot.get("models", []) if m["name"] == name), None)
    if model is None:
        raise GatewayError("model_not_found", param="model")
    if model["lifecycle"] == "retired":
        raise GatewayError("model_retired", param="model")
    if model["kind"] != "chat":
        raise GatewayError(
            "invalid_request", message="This model does not write answers in this format.", param="model"
        )
    now = datetime.now(UTC)
    allowed = any(
        m["project_id"] == str(call.caller.project_id)
        and m["model_id"] == model["id"]
        and (m["expires_at"] is None or datetime.fromisoformat(m["expires_at"]) > now)
        for m in snapshot.get("project_models", [])
    )
    if call.caller.model_ids is not None:
        allowed = allowed and model["id"] in {str(m) for m in call.caller.model_ids}
    if not allowed:
        raise GatewayError("model_not_allowed", param="model")
    found: dict[str, Any] = model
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

    if request.tools and not model["supports_tools"]:
        raise mismatch("tools")
    media = set(model["input_media"])
    for message in request.messages:
        if isinstance(message.content, list):
            for part in message.content:
                kind = MEDIA.get(str(part.get("type"))) if isinstance(part, dict) else None
                if kind is not None and kind not in media:
                    raise mismatch("messages")
    if (
        model["context_tokens"]
        and math.ceil(len(json.dumps(data["messages"]).encode()) / BYTES_PER_TOKEN) > (model["context_tokens"])
    ):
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
    # The output limit: the caller's own, at most the model's; without one, the project's, at most the model's.
    field = "max_completion_tokens" if request.max_completion_tokens is not None else "max_tokens"
    asked = request.max_completion_tokens if request.max_completion_tokens is not None else request.max_tokens
    most = model["max_output_tokens"]
    if asked is not None and most is not None and asked > most:
        if not adjust:
            raise mismatch(field)
        sent[field] = most
        call.warnings.append(warning("value_reduced", field, asked, most))
    elif asked is None and (standard := project.get("default_max_output_tokens")) is not None:
        used = min(standard, most) if most is not None else standard
        sent["max_completion_tokens"] = used
        call.warnings.append(warning("value_replaced", "max_completion_tokens", None, used))

    return sent


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
