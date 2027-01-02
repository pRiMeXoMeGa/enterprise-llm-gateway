"""Translation between OpenAI's two chat formats, Chat Completions and Responses, for a provider that speaks only
one of them. Fields follow OpenAI's own guide to moving between the two.

A request is translated only when nothing of its meaning is lost: a field the other format cannot say is refused
with model_mismatch, naming it. A part that the other format lacks and that does not change what is asked, such as
a reasoning summary or a speaker's name, is left out with a warning; so is a default that differs between the two
formats, such as whether a tool is strict. The answer, and each part of a stream, is translated back into the
caller's format, with the same token counts, so the cost is the same either way. An answer that cannot be
translated is the provider's error, as one that cannot be read.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

from llm_gateway.adapters import UNREADABLE, Piece, Usage
from llm_gateway.adapters.openai_responses import ENDS, shown
from llm_gateway.errors import GatewayError

type Note = tuple[str, str, object, object]  # a warning: its code, field, what was asked for and what was used
NO_COUNTS = "The provider's answer had no token counts, so its cost is unknown."
KEPT = ("model", "stream", "temperature", "top_p", "parallel_tool_calls", "prompt_cache_key")
FINISHES = {"max_output_tokens": "length", "content_filter": "content_filter"}


@contextmanager
def readable() -> Iterator[None]:
    """An answer of another shape than its format's is the provider's error, never ours: ours is tried again, and
    the provider may already have charged."""
    try:
        yield
    except KeyError, TypeError, ValueError, AttributeError, IndexError:
        raise GatewayError("provider_error", message=UNREADABLE) from None


def _str(given: object) -> str:
    if not isinstance(given, str):
        raise ValueError("not text")
    return given


def mismatch(field: str) -> GatewayError:
    return GatewayError(
        "model_mismatch", message="The provider's format cannot say this field the same way.", param=field
    )


# Requests ------------------------------------------------------------------------------------------------------


def chat_from_responses(given: dict[str, Any]) -> tuple[dict[str, Any], list[Note]]:
    """A Responses request as Chat Completions, and the warnings for what changed."""
    out = {k: given[k] for k in KEPT if k in given}
    notes: list[Note] = []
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
    if given.get("max_output_tokens") is not None:
        out["max_completion_tokens"] = given["max_output_tokens"]
    for key, value in (given.get("reasoning") or {}).items():
        if key == "effort":
            out["reasoning_effort"] = value
        elif value is not None:
            notes.append(("value_removed", f"reasoning.{key}", None, None))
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
        if any(t.get("strict") is None for t in given["tools"]):  # strict unless it says not, in this format only
            notes.append(("value_replaced", "tools.strict", None, "false"))
    if "tool_choice" in given:
        choice = given["tool_choice"]
        if isinstance(choice, dict):
            if choice.get("type") != "function" or not isinstance(choice.get("name"), str):
                raise mismatch("tool_choice")
            choice = {"type": "function", "function": {"name": choice["name"]}}
        out["tool_choice"] = choice
    notes += [("value_removed", f"stream_options.{k}", None, None) for k in given.get("stream_options") or {}]
    return out, notes


def _chat_item(item: object, messages: list[dict[str, Any]]) -> None:
    if not isinstance(item, dict):
        raise mismatch("input")
    kind = item.get("type", "message")
    if kind == "message" and item.get("role") in ("user", "system", "developer", "assistant"):
        content = item.get("content")
        parts = content if isinstance(content, str) else _chat_parts(content)
        messages.append({"role": item["role"], "content": parts})
    elif kind == "function_call":
        function = {"name": item.get("name"), "arguments": item.get("arguments")}
        call = {"id": item.get("call_id"), "type": "function", "function": function}
        last = messages[-1] if messages else {}
        if last.get("role") == "assistant" and last.get("content") is None and "tool_calls" in last:
            last["tool_calls"].append(call)  # calls made together are one message in the chat format
        else:
            messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
    elif kind == "function_call_output":
        output = item.get("output")
        content = output if isinstance(output, str) else _chat_parts(output)
        messages.append({"role": "tool", "tool_call_id": item.get("call_id"), "content": content})
    else:
        raise mismatch("input")  # reasoning items and references are kept only by the Responses format


def _chat_parts(parts: object) -> list[Any]:
    if not isinstance(parts, list):
        raise mismatch("input")
    out: list[Any] = []
    for part in parts:
        if not isinstance(part, dict):
            raise mismatch("input")
        kind = part.get("type")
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


def responses_from_chat(given: dict[str, Any]) -> tuple[dict[str, Any], list[Note]]:
    """A Chat Completions request as Responses, and the warnings for what changed."""
    for field in ("seed", "stop", "presence_penalty", "frequency_penalty", "top_logprobs"):
        if given.get(field) is not None:
            raise mismatch(field)
    if given.get("n") not in (None, 1):
        raise mismatch("n")
    if given.get("logprobs"):
        raise mismatch("logprobs")
    out = {k: given[k] for k in KEPT if k in given}
    out["input"] = [item for m in given["messages"] for item in _response_items(m)]
    notes: list[Note] = [
        ("value_removed", f"messages.{field}", None, None)
        for field in ("name", "refusal")
        if any(m.get(field) is not None for m in given["messages"])
    ]
    limit = given.get("max_completion_tokens")
    if limit is None:
        limit = given.get("max_tokens")
    if limit is not None:
        out["max_output_tokens"] = limit
    if given.get("reasoning_effort") is not None:
        out["reasoning"] = {"effort": given["reasoning_effort"]}
    text: dict[str, Any] = {}
    if given.get("verbosity") is not None:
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
        functions = [t.get("function") or {} for t in given["tools"]]  # not strict unless it says so, as in chat
        out["tools"] = [{"type": "function", **f, "strict": f.get("strict") or False} for f in functions]
    if "tool_choice" in given:
        choice = given["tool_choice"]
        if isinstance(choice, dict):
            name = (choice.get("function") or {}).get("name") if choice.get("type") == "function" else None
            if not isinstance(name, str):
                raise mismatch("tool_choice")
            choice = {"type": "function", "name": name}
        out["tool_choice"] = choice
    # include_usage is the Gateway's own to answer, as in every chat stream; the rest cannot be said
    options = given.get("stream_options") or {}
    notes += [("value_removed", f"stream_options.{k}", None, None) for k in options if k != "include_usage"]
    return out, notes


def _response_items(message: dict[str, Any]) -> list[dict[str, Any]]:
    role, content = message["role"], message.get("content")
    if role == "tool":
        return [{"type": "function_call_output", "call_id": message.get("tool_call_id"), "output": _text(content)}]
    items: list[dict[str, Any]] = []
    if role == "assistant":
        if content is not None:
            items.append({"role": "assistant", "content": _text(content)})
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            items.append(
                {
                    "type": "function_call",
                    "call_id": call.get("id"),
                    "name": function.get("name"),
                    "arguments": function.get("arguments"),
                }
            )
        return items
    return [{"role": role, "content": content if isinstance(content, str) else _response_parts(content)}]


def _response_parts(parts: object) -> list[dict[str, Any]]:
    if not isinstance(parts, list):
        raise mismatch("messages")
    out = []
    for part in parts:
        if not isinstance(part, dict):
            raise mismatch("messages")
        kind = part.get("type")
        if kind == "text":
            out.append({"type": "input_text", "text": part["text"]})
        elif kind == "image_url" and isinstance(part.get("image_url"), dict):
            image = part["image_url"]
            detail = {"detail": image["detail"]} if "detail" in image else {}
            out.append({"type": "input_image", "image_url": image.get("url"), **detail})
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
    with readable():
        choice = body["choices"][0]
        message, rid = choice["message"], str(body.get("id", ""))
        content: list[dict[str, Any]] = []
        if message.get("content") is not None and _str(message["content"]):
            content.append(_part(message["content"]))
        if message.get("refusal") is not None:
            content.append({"type": "refusal", "refusal": _str(message["refusal"])})
        output: list[dict[str, Any]] = []
        if content:
            output.append(
                {"id": f"msg_{rid}", "type": "message", "role": "assistant", "status": "completed", "content": content}
            )
        for call in message.get("tool_calls") or []:
            function = call["function"]
            output.append(_function_call(_str(call["id"]), _str(function["name"]), _str(function["arguments"])))
        status, details = _status(choice.get("finish_reason"))
        return _response(f"resp_{rid}", body.get("created", 0), status, details, output)


def chat_of_response(body: dict[str, Any]) -> dict[str, Any]:
    """A response as a chat.completion, with one choice."""
    with readable():
        text, refusal, calls = "", "", []
        for item in body["output"]:
            if item.get("type") == "message":
                for part in item.get("content") or []:
                    if part.get("type") == "output_text":
                        text += _str(part["text"])
                    elif part.get("type") == "refusal":
                        refusal += _str(part["refusal"])
            elif item.get("type") == "function_call":
                function = {"name": _str(item["name"]), "arguments": _str(item["arguments"])}
                calls.append({"id": _str(item["call_id"]), "type": "function", "function": function})
        message: dict[str, Any] = {"role": "assistant", "content": text or None}
        if refusal:
            message["refusal"] = refusal
        if calls:
            message["tool_calls"] = calls
        choice = {"index": 0, "message": message, "finish_reason": _finish(body, bool(calls)), "logprobs": None}
        return {
            "id": f"chatcmpl-{body.get('id', '')}",
            "object": "chat.completion",
            "created": body.get("created_at", 0),
            "choices": [choice],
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
    """Why the answer ended, as chat says it. Cut short by a limit comes first: a call may then be cut short too."""
    if response.get("status") == "incomplete":
        return FINISHES.get(str((response.get("incomplete_details") or {}).get("reason")), "stop")
    return "tool_calls" if called else "stop"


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


def _part(text: str) -> dict[str, Any]:
    return {"type": "output_text", "text": text, "annotations": []}


# Streams -------------------------------------------------------------------------------------------------------


class _ChatToResponses:
    """The state of a chat stream told as Responses events, numbered from 0. Each item opens as it begins and
    closes at the end; the message holds its text and its refusal, each part in the order it began."""

    def __init__(self) -> None:
        self.n, self.rid, self.created, self.started = 0, "", 0, False
        self.items: list[dict[str, Any]] = []
        self.message: dict[str, Any] | None = None
        self.calls: dict[int, dict[str, Any]] = {}
        self.finish: object = None

    def event(self, kind: str, **fields: Any) -> dict[str, Any]:
        self.n += 1
        return {"type": kind, "sequence_number": self.n - 1, **fields}

    def where(self, item: dict[str, Any]) -> dict[str, Any]:
        return {"item_id": item["id"], "output_index": self.items.index(item)}

    def feed(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.started:
            self.started, self.rid, self.created = True, f"resp_{body.get('id', '')}", body.get("created", 0)
            opened = _response(self.rid, self.created, "in_progress", None, [])
            out += [
                self.event("response.created", response=opened),
                self.event("response.in_progress", response=opened),
            ]
        for choice in body.get("choices") or []:
            delta = choice.get("delta") or {}
            for kind in ("content", "refusal"):
                if delta.get(kind) is not None and _str(delta[kind]):
                    out += self.written(kind, delta[kind])
            for given in delta.get("tool_calls") or []:
                out += self.called(given)
            self.finish = choice.get("finish_reason") or self.finish
        return out

    def written(self, kind: str, delta: str) -> list[dict[str, Any]]:
        out = []
        if self.message is None:
            self.message = {"id": f"msg_{self.rid}", "type": "message", "role": "assistant", "status": "in_progress"}
            self.message["parts"] = []
            self.items.append(self.message)
            added = self.event("response.output_item.added", output_index=0, item=_shown(self.message))
            out.append({**added, "output_index": self.items.index(self.message)})
        parts: list[dict[str, Any]] = self.message["parts"]
        part = next((p for p in parts if p["kind"] == kind), None)
        if part is None:
            part = {"kind": kind, "said": ""}
            parts.append(part)
            place = {**self.where(self.message), "content_index": parts.index(part)}
            out.append(self.event("response.content_part.added", **place, part=_full(part)))
        part["said"] += delta
        place = {**self.where(self.message), "content_index": parts.index(part)}
        if kind == "refusal":
            out.append(self.event("response.refusal.delta", **place, delta=delta))
        else:
            out.append(self.event("response.output_text.delta", **place, delta=delta, logprobs=[]))
        return out

    def called(self, given: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        function = given.get("function") or {}
        call = self.calls.get(given.get("index", 0))
        if call is None:
            call = _function_call(_str(given.get("id")), _str(function.get("name")), "", "in_progress")
            self.calls[given.get("index", 0)] = call
            self.items.append(call)
            out.append(self.event("response.output_item.added", output_index=self.items.index(call), item=dict(call)))
        if function.get("arguments"):
            call["arguments"] += _str(function["arguments"])
            out.append(
                self.event("response.function_call_arguments.delta", **self.where(call), delta=function["arguments"])
            )
        return out

    def end(self, usage: Usage) -> list[dict[str, Any]]:
        out = []
        for item in self.items:
            item["status"] = "completed"
            if item is self.message:
                for index, part in enumerate(item["parts"]):
                    place = {**self.where(item), "content_index": index}
                    if part["kind"] == "refusal":
                        out.append(self.event("response.refusal.done", **place, refusal=part["said"]))
                    else:
                        out.append(self.event("response.output_text.done", **place, text=part["said"], logprobs=[]))
                    out.append(self.event("response.content_part.done", **place, part=_full(part)))
            else:
                done = {"name": item["name"], "arguments": item["arguments"]}
                out.append(self.event("response.function_call_arguments.done", **self.where(item), **done))
            out.append(self.event("response.output_item.done", output_index=self.items.index(item), item=_shown(item)))
        status, details = _status(self.finish)
        final = _response(self.rid, self.created, status, details, [_shown(i) for i in self.items])
        kind = "response.completed" if status == "completed" else "response.incomplete"
        out.append(self.event(kind, response={**final, "usage": shown(usage)}))
        return out


def _full(part: dict[str, Any]) -> dict[str, Any]:
    return {"type": "refusal", "refusal": part["said"]} if part["kind"] == "refusal" else _part(part["said"])


def _shown(item: dict[str, Any]) -> dict[str, Any]:
    if item["type"] != "message":
        return dict(item)
    content = [_full(p) for p in item["parts"]] if item["status"] == "completed" else []
    return {k: v for k, v in item.items() if k != "parts"} | {"content": content}


async def responses_of_chat_stream(pieces: AsyncIterator[Piece]) -> AsyncIterator[Piece]:
    """Chat chunks as Responses events. The last event has the counts, which a chat stream sends after its text."""
    told = _ChatToResponses()
    usage: Usage | None = None
    async for piece in pieces:
        usage = piece.usage or usage
        with readable():
            out = told.feed(piece.body)
        for e in out:
            yield Piece(e, None, 0, last=False)
    if usage is None:
        raise GatewayError("provider_error", message=NO_COUNTS)
    out = told.end(usage)
    for e in out[:-1]:
        yield Piece(e, None, 0, last=False)
    yield Piece(out[-1], usage, 0, last=True)


async def chat_of_responses_stream(pieces: AsyncIterator[Piece]) -> AsyncIterator[Piece]:
    """Responses events as chat chunks, for one choice. The counts come with the chunk that finishes."""
    rid, created = "chatcmpl-", 0
    calls: dict[int, int] = {}  # the output index of each function call, and its index among the calls

    def chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
        choice = {"index": 0, "delta": delta, "finish_reason": finish, "logprobs": None}
        return {"id": rid, "object": "chat.completion.chunk", "created": created, "choices": [choice]}

    async for piece in pieces:
        with readable():
            said = _said(piece.body, calls)
            if piece.body["type"] == "response.created":
                response = piece.body["response"]
                rid, created = f"chatcmpl-{response.get('id', '')}", response.get("created_at", 0)
        for delta, finish in said:
            yield Piece(chunk(delta, finish), piece.usage if finish else None, 0, last=finish is not None)


def _said(body: dict[str, Any], calls: dict[int, int]) -> list[tuple[dict[str, Any], str | None]]:
    """What one Responses event says as chat: deltas, each with the finish reason of the last one."""
    kind = body["type"]
    if kind == "response.created":
        return [({"role": "assistant", "content": ""}, None)]
    if kind == "response.output_text.delta":
        return [({"content": _str(body["delta"])}, None)]
    if kind == "response.refusal.delta":
        return [({"refusal": _str(body["delta"])}, None)]
    if kind == "response.output_item.added" and body["item"].get("type") == "function_call":
        item = body["item"]
        calls[body["output_index"]] = len(calls)
        function = {"name": _str(item["name"]), "arguments": item.get("arguments") or ""}
        call = {"index": calls[body["output_index"]], "id": _str(item["call_id"]), "type": "function"}
        return [({"tool_calls": [{**call, "function": function}]}, None)]
    if kind == "response.function_call_arguments.delta" and body.get("output_index") in calls:
        call = {"index": calls[body["output_index"]], "function": {"arguments": _str(body["delta"])}}
        return [({"tool_calls": [call]}, None)]
    if kind in ENDS:
        return [({}, _finish(body["response"], bool(calls)))]
    return []
