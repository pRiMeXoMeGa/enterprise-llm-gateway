"""Translation between OpenAI's two chat formats, Chat Completions and Responses, for a provider that speaks only
one of them. Fields follow OpenAI's own guide to moving between the two.

A request is translated only when nothing of its meaning is lost: a field the other format cannot say is refused
with model_mismatch, naming it. A part that only shapes the reply's form and that the other format lacks, such as
a reasoning summary, is left out and named, so the caller gets a warning. The answer, and each part of a stream, is
translated back into the caller's format, with the same token counts, so the cost is the same either way.
"""

from collections.abc import AsyncIterator
from typing import Any

from llm_gateway.adapters import Piece, Usage
from llm_gateway.adapters.openai_responses import ENDS, shown
from llm_gateway.errors import GatewayError

NO_COUNTS = "The provider's answer had no token counts, so its cost is unknown."
KEPT = ("model", "stream", "temperature", "top_p", "parallel_tool_calls", "prompt_cache_key")
FINISHES = {"max_output_tokens": "length", "content_filter": "content_filter"}


def mismatch(field: str) -> GatewayError:
    return GatewayError(
        "model_mismatch", message="The provider's format cannot say this field the same way.", param=field
    )


# Requests ------------------------------------------------------------------------------------------------------


def chat_from_responses(given: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """A Responses request as Chat Completions, and the fields left out."""
    out = {k: given[k] for k in KEPT if k in given}
    removed: list[str] = []
    if given.get("include"):
        raise mismatch("include")  # asks for parts that only the Responses format gives
    messages: list[dict[str, Any]] = []
    if given.get("instructions"):
        messages.append({"role": "system", "content": given["instructions"]})
    if isinstance(given["input"], str):
        messages.append({"role": "user", "content": given["input"]})
    else:
        for item in given["input"]:
            _chat_item(item, messages)
    out["messages"] = messages
    if "max_output_tokens" in given:
        out["max_completion_tokens"] = given["max_output_tokens"]
    for key, value in (given.get("reasoning") or {}).items():
        if key == "effort":
            out["reasoning_effort"] = value
        elif value is not None:
            removed.append(f"reasoning.{key}")
    for key, value in (given.get("text") or {}).items():
        if key == "verbosity":
            out["verbosity"] = value
        elif key == "format":
            if not isinstance(value, dict) or value.get("type") not in ("text", "json_object", "json_schema"):
                raise mismatch("text.format")
            if value["type"] == "json_schema":
                out["response_format"] = {"type": "json_schema", "json_schema": _without_type(value)}
            elif value["type"] == "json_object":
                out["response_format"] = {"type": "json_object"}
        else:
            raise mismatch(f"text.{key}")
    if "tools" in given:
        out["tools"] = [{"type": "function", "function": _without_type(t)} for t in given["tools"]]
    if "tool_choice" in given:
        choice = given["tool_choice"]
        if isinstance(choice, dict):
            if choice.get("type") != "function" or not isinstance(choice.get("name"), str):
                raise mismatch("tool_choice")
            choice = {"type": "function", "function": {"name": choice["name"]}}
        out["tool_choice"] = choice
    if given.get("stream_options"):
        removed.append("stream_options")
    return out, removed


def _chat_item(item: object, messages: list[dict[str, Any]]) -> None:
    if not isinstance(item, dict):
        raise mismatch("input")
    kind = item.get("type", "message")
    if kind == "message" and item.get("role") in ("user", "system", "developer", "assistant"):
        content = item.get("content")
        messages.append(
            {"role": item["role"], "content": content if isinstance(content, str) else _chat_parts(content)}
        )
    elif kind == "function_call":
        call = {
            "id": item.get("call_id"),
            "type": "function",
            "function": {"name": item.get("name"), "arguments": item.get("arguments")},
        }
        last = messages[-1] if messages else {}
        if last.get("role") == "assistant" and last.get("content") is None and "tool_calls" in last:
            last["tool_calls"].append(call)  # calls made together are one message in the chat format
        else:
            messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
    elif kind == "function_call_output":
        output = item.get("output")
        messages.append(
            {
                "role": "tool",
                "tool_call_id": item.get("call_id"),
                "content": output if isinstance(output, str) else _chat_parts(output),
            }
        )
    else:
        raise mismatch("input")  # reasoning items and references are kept only by the Responses format


def _chat_parts(parts: object) -> list[dict[str, Any]]:
    if not isinstance(parts, list):
        raise mismatch("input")
    out = []
    for part in parts:
        kind = part.get("type") if isinstance(part, dict) else None
        if kind in ("input_text", "output_text") and isinstance(part.get("text"), str):
            out.append({"type": "text", "text": part["text"]})
        elif kind == "input_image" and isinstance(part.get("image_url"), str):
            image = {"url": part["image_url"]}
            if "detail" in part:
                image["detail"] = part["detail"]
            out.append({"type": "image_url", "image_url": image})
        elif kind == "input_file" and not set(part) - {"type", "file_data", "file_id", "filename"}:
            out.append({"type": "file", "file": _without_type(part)})
        elif kind == "input_audio":
            out.append(part)
        else:
            raise mismatch("input")  # a file at an address, or an image by its ID
    return out


def responses_from_chat(given: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """A Chat Completions request as Responses, and the fields left out."""
    for field in ("seed", "stop", "presence_penalty", "frequency_penalty", "top_logprobs"):
        if given.get(field) is not None:
            raise mismatch(field)
    if given.get("n") not in (None, 1):
        raise mismatch("n")
    if given.get("logprobs"):
        raise mismatch("logprobs")
    out = {k: given[k] for k in KEPT if k in given}
    out["input"] = [item for m in given["messages"] for item in _response_items(m)]
    limit = given.get("max_completion_tokens", given.get("max_tokens"))
    if limit is not None:
        out["max_output_tokens"] = limit
    if "reasoning_effort" in given:
        out["reasoning"] = {"effort": given["reasoning_effort"]}
    text: dict[str, Any] = {}
    if "verbosity" in given:
        text["verbosity"] = given["verbosity"]
    if (form := given.get("response_format")) is not None:
        if not isinstance(form, dict) or form.get("type") not in ("text", "json_object", "json_schema"):
            raise mismatch("response_format")
        schema = form.get("json_schema") if form["type"] == "json_schema" else {}
        if not isinstance(schema, dict):
            raise mismatch("response_format")
        text["format"] = {"type": form["type"], **schema}
    if text:
        out["text"] = text
    if "tools" in given:
        out["tools"] = [{"type": "function", **(t.get("function") or {})} for t in given["tools"]]
    if "tool_choice" in given:
        choice = given["tool_choice"]
        if isinstance(choice, dict):
            name = (choice.get("function") or {}).get("name") if choice.get("type") == "function" else None
            if not isinstance(name, str):
                raise mismatch("tool_choice")
            choice = {"type": "function", "name": name}
        out["tool_choice"] = choice
    return out, []  # stream_options is the Gateway's own to answer, as with every chat stream


def _response_items(message: dict[str, Any]) -> list[dict[str, Any]]:
    role, content = message["role"], message.get("content")
    if role == "tool":
        return [{"type": "function_call_output", "call_id": message.get("tool_call_id"), "output": _text(content)}]
    items: list[dict[str, Any]] = []
    if role == "assistant":
        if content is not None:
            items.append({"role": "assistant", "content": _text(content)})
        items += [
            {
                "type": "function_call",
                "call_id": c.get("id"),
                "name": (c.get("function") or {}).get("name"),
                "arguments": (c.get("function") or {}).get("arguments"),
            }
            for c in message.get("tool_calls") or []
        ]
        return items
    return [{"role": role, "content": content if isinstance(content, str) else _response_parts(content)}]


def _response_parts(parts: object) -> list[dict[str, Any]]:
    if not isinstance(parts, list):
        raise mismatch("messages")
    out = []
    for part in parts:
        kind = part.get("type") if isinstance(part, dict) else None
        if kind == "text":
            out.append({"type": "input_text", "text": part["text"]})
        elif kind == "image_url" and isinstance(part.get("image_url"), dict):
            image = part["image_url"]
            out.append(
                {
                    "type": "input_image",
                    "image_url": image.get("url"),
                    **({"detail": image["detail"]} if "detail" in image else {}),
                }
            )
        elif kind == "file" and isinstance(part.get("file"), dict):
            out.append({"type": "input_file", **part["file"]})
        else:
            raise mismatch("messages")  # sound, which the Responses format does not take
    return out


def _text(content: object) -> str:
    """Text as one string: a list of text parts joined, as both formats read it."""
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(p, dict) and p.get("type") == "text" for p in content):
        return "".join(str(p.get("text", "")) for p in content)
    raise mismatch("messages")


def _without_type(given: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in given.items() if k != "type"}


# Answers -------------------------------------------------------------------------------------------------------


def response_of_chat(body: dict[str, Any]) -> dict[str, Any]:
    """A chat.completion as a response: its first choice, as the Responses format has one."""
    choice = body["choices"][0]
    message, rid = choice["message"], str(body.get("id", ""))
    content: list[dict[str, Any]] = []
    if isinstance(message.get("content"), str) and message["content"]:
        content.append({"type": "output_text", "text": message["content"], "annotations": []})
    if isinstance(message.get("refusal"), str):
        content.append({"type": "refusal", "refusal": message["refusal"]})
    output: list[dict[str, Any]] = []
    if content:
        output.append(
            {"id": f"msg_{rid}", "type": "message", "role": "assistant", "status": "completed", "content": content}
        )
    output += [
        _function_call(c["id"], c["function"]["name"], c["function"]["arguments"])
        for c in message.get("tool_calls") or []
    ]
    status, details = _status(choice.get("finish_reason"))
    return _response(f"resp_{rid}", body.get("created", 0), status, details, output)


def chat_of_response(body: dict[str, Any]) -> dict[str, Any]:
    """A response as a chat.completion, with one choice."""
    text, refusal, calls = "", "", []
    for item in body["output"]:
        if item.get("type") == "message":
            for part in item.get("content") or []:
                text += part.get("text", "") if part.get("type") == "output_text" else ""
                refusal += part.get("refusal", "") if part.get("type") == "refusal" else ""
        elif item.get("type") == "function_call":
            calls.append(
                {
                    "id": item["call_id"],
                    "type": "function",
                    "function": {"name": item["name"], "arguments": item["arguments"]},
                }
            )
    message: dict[str, Any] = {"role": "assistant", "content": text or None}
    if refusal:
        message["refusal"] = refusal
    if calls:
        message["tool_calls"] = calls
    return {
        "id": f"chatcmpl-{body.get('id', '')}",
        "object": "chat.completion",
        "created": body.get("created_at", 0),
        "choices": [{"index": 0, "message": message, "finish_reason": _finish(body, bool(calls)), "logprobs": None}],
    }


def _function_call(call_id: str, name: str, arguments: str, status: str = "completed") -> dict[str, Any]:
    return {
        "id": f"fc_{call_id}",
        "type": "function_call",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
        "status": status,
    }


def _status(finish: object) -> tuple[str, dict[str, str] | None]:
    if finish == "length":
        return "incomplete", {"reason": "max_output_tokens"}
    if finish == "content_filter":
        return "incomplete", {"reason": "content_filter"}
    return "completed", None


def _finish(response: dict[str, Any], called: bool) -> str:
    if called:
        return "tool_calls"
    reason = (response.get("incomplete_details") or {}).get("reason")
    return FINISHES.get(str(reason), "stop") if response.get("status") == "incomplete" else "stop"


def _response(rid: str, created: object, status: str, details: object, output: list[Any]) -> dict[str, Any]:
    return {
        "id": rid,
        "object": "response",
        "created_at": created,
        "status": status,
        "incomplete_details": details,
        "error": None,
        "model": "",
        "output": output,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "store": False,
        "usage": None,
    }


# Streams -------------------------------------------------------------------------------------------------------


async def responses_of_chat_stream(pieces: AsyncIterator[Piece]) -> AsyncIterator[Piece]:
    """Chat chunks as Responses events, numbered from 0. Each item opens as it begins and closes at the end; the
    last event has the counts, which a chat stream sends after its last text."""
    n, rid, created = 0, "", 0
    items: list[dict[str, Any]] = []
    message: dict[str, Any] | None = None
    calls: dict[int, dict[str, Any]] = {}
    finish: object = None
    usage: Usage | None = None

    def event(kind: str, **fields: Any) -> dict[str, Any]:
        nonlocal n
        n += 1
        return {"type": kind, "sequence_number": n - 1, **fields}

    def where(item: dict[str, Any]) -> dict[str, Any]:
        return {"item_id": item["id"], "output_index": items.index(item)}

    started = False
    async for piece in pieces:
        usage = piece.usage or usage
        body, out = piece.body, []
        if not started:
            started, rid, created = True, f"resp_{body.get('id', '')}", body.get("created", 0)
            opened = _response(rid, created, "in_progress", None, [])
            out += [event("response.created", response=opened), event("response.in_progress", response=opened)]
        for choice in body.get("choices") or []:
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str) and delta["content"]:
                if message is None:
                    message = {
                        "id": f"msg_{rid}",
                        "type": "message",
                        "role": "assistant",
                        "status": "in_progress",
                        "content": [],
                        "text": "",
                    }
                    items.append(message)
                    out.append(
                        event("response.output_item.added", output_index=items.index(message), item=_shown(message))
                    )
                    out.append(event("response.content_part.added", **where(message), content_index=0, part=_part("")))
                message["text"] += delta["content"]
                out.append(
                    event(
                        "response.output_text.delta",
                        **where(message),
                        content_index=0,
                        delta=delta["content"],
                        logprobs=[],
                    )
                )
            for given in delta.get("tool_calls") or []:
                function = given.get("function") or {}
                call = calls.get(given.get("index", 0))
                if call is None:
                    call = _function_call(str(given.get("id")), str(function.get("name")), "", "in_progress")
                    calls[given.get("index", 0)] = call
                    items.append(call)
                    out.append(event("response.output_item.added", output_index=items.index(call), item=dict(call)))
                if function.get("arguments"):
                    call["arguments"] += function["arguments"]
                    out.append(
                        event("response.function_call_arguments.delta", **where(call), delta=function["arguments"])
                    )
            finish = choice.get("finish_reason") or finish
        for i, e in enumerate(out):
            yield Piece(e, None, piece.text_bytes if i == 0 else 0, last=False)
    if usage is None:
        raise GatewayError("provider_error", message=NO_COUNTS)
    out = []
    for item in items:
        item["status"] = "completed"
        if item is message:
            out.append(
                event("response.output_text.done", **where(item), content_index=0, text=item["text"], logprobs=[])
            )
            out.append(event("response.content_part.done", **where(item), content_index=0, part=_part(item["text"])))
        else:
            out.append(
                event(
                    "response.function_call_arguments.done",
                    **where(item),
                    name=item["name"],
                    arguments=item["arguments"],
                )
            )
        out.append(event("response.output_item.done", output_index=items.index(item), item=_shown(item)))
    status, details = _status(finish)
    final = _response(rid, created, status, details, [_shown(i) for i in items])
    out.append(
        event(
            "response.completed" if status == "completed" else "response.incomplete",
            response={**final, "usage": shown(usage)},
        )
    )
    for e in out[:-1]:
        yield Piece(e, None, 0, last=False)
    yield Piece(out[-1], usage, 0, last=True)


def _part(text: str) -> dict[str, Any]:
    return {"type": "output_text", "text": text, "annotations": []}


def _shown(item: dict[str, Any]) -> dict[str, Any]:
    if item["type"] != "message":
        return dict(item)
    content = [_part(item["text"])] if item["status"] == "completed" else []
    return {k: v for k, v in item.items() if k != "text"} | {"content": content}


async def chat_of_responses_stream(pieces: AsyncIterator[Piece]) -> AsyncIterator[Piece]:
    """Responses events as chat chunks, for one choice. The counts come with the chunk that finishes."""
    rid, created = "chatcmpl-", 0
    calls: dict[int, int] = {}  # the output index of each function call, and its index among the calls

    def chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
        choice = {"index": 0, "delta": delta, "finish_reason": finish, "logprobs": None}
        return {"id": rid, "object": "chat.completion.chunk", "created": created, "choices": [choice]}

    async for piece in pieces:
        body, kind = piece.body, piece.body["type"]
        if kind == "response.created":
            rid, created = f"chatcmpl-{body['response'].get('id', '')}", body["response"].get("created_at", 0)
            yield Piece(chunk({"role": "assistant", "content": ""}), None, 0, last=False)
        elif kind == "response.output_text.delta":
            yield Piece(chunk({"content": body["delta"]}), None, piece.text_bytes, last=False)
        elif kind == "response.refusal.delta":
            yield Piece(chunk({"refusal": body["delta"]}), None, piece.text_bytes, last=False)
        elif kind == "response.output_item.added" and body["item"].get("type") == "function_call":
            item = body["item"]
            calls[body["output_index"]] = len(calls)
            call = {"index": calls[body["output_index"]], "id": item.get("call_id"), "type": "function"}
            call["function"] = {"name": item.get("name"), "arguments": item.get("arguments") or ""}
            yield Piece(chunk({"tool_calls": [call]}), None, 0, last=False)
        elif kind == "response.function_call_arguments.delta" and body.get("output_index") in calls:
            call = {"index": calls[body["output_index"]], "function": {"arguments": body["delta"]}}
            yield Piece(chunk({"tool_calls": [call]}), None, piece.text_bytes, last=False)
        elif kind in ENDS:
            yield Piece(chunk({}, _finish(body["response"], bool(calls))), piece.usage, 0, last=True)
