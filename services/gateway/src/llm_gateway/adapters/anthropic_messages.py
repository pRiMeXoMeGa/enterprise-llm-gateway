"""Anthropic's Messages format: Claude from Anthropic, and from Microsoft Foundry (connection types anthropic and
azure_foundry). Checked on 2027-01-02 against Anthropic's pages on the Messages API, streaming and errors.

A chat request is translated into Messages, and the answer and each part of a stream back into chat parts, so a
Responses request reaches Claude through the chat format (adapters/translate.py). The rules of
docs/architecture/providers.md hold:

- Same meaning, or a clear refusal. What Anthropic has no way to say, such as several answers or token
  probabilities, is always refused. temperature, top_p, seed and the penalties are only hints to the model, and the
  newest API version refuses the first two on every model: they are removed with a warning, or refused when the
  project does not allow changes.
- Same token counts. Anthropic leaves what it read from or wrote to its cache out of input_tokens, so both are added
  back; what it wrote is priced as cache_write_token.
- Same finish reasons. An answer that must be thrown away, such as one whose schema was not kept, is the provider's
  error, never a finished answer.
- Hidden reasoning stays with Anthropic: its thinking blocks are counted, never passed on.
"""

import json
import time
from collections.abc import Mapping
from typing import Any

from llm_gateway.adapters import UNREADABLE, Answer, Piece, Usage, count, error_for, sendable
from llm_gateway.errors import GatewayError
from llm_shared.provider_route import ANTHROPIC_VERSION

type Note = tuple[str, str, object, object]  # a warning: its code, field, what was asked for and what was used

FINISHES = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "tool_use": "tool_calls",
    "refusal": "content_filter",
}
HINTS = ("temperature", "top_p", "seed", "presence_penalty", "frequency_penalty", "verbosity", "prompt_cache_key")
NEVER = ("logprobs", "top_logprobs")  # what Anthropic cannot give, so the answer would lack it
IMAGES = ("image/jpeg", "image/png", "image/gif", "image/webp")
BUSY = ("overloaded_error", "rate_limit_error")  # in a stream: wait and try again


def _mismatch(field: str) -> GatewayError:
    return GatewayError("model_mismatch", message="Anthropic's format cannot say this field the same way.", param=field)


def _invalid(message: str, field: str) -> GatewayError:
    return GatewayError("invalid_request", message=message, param=field)


class AnthropicMessages:
    wire = "messages"

    def __init__(self, path: str, *, inference_geo: str | None = None) -> None:
        self.path = path  # after the account's base path
        self.headers = {"anthropic-version": ANTHROPIC_VERSION}
        self.key_header: str | None = "x-api-key"  # at Anthropic, and for Claude on Microsoft Foundry too
        self._geo = inference_geo

    def fit(self, sent: dict[str, Any], adjust: bool) -> tuple[dict[str, Any], list[Note]]:
        """The request without what Anthropic cannot take, and a warning for each; or the refusal."""
        notes: list[Note] = []
        for field in NEVER:
            if sent.get(field):
                raise _mismatch(field)
        if (sent.get("n") or 1) > 1:
            raise _mismatch("n")
        kind = (sent.get("response_format") or {}).get("type")
        if kind not in (None, "text", "json_schema"):
            raise _mismatch("response_format")  # no way to ask for any JSON without a schema
        kept = {k: v for k, v in sent.items() if k not in NEVER and k != "n"}
        messages = []
        for i, message in enumerate(kept.get("messages") or []):
            if isinstance(message, dict):  # other shapes are refused when the request is made
                if message.get("name") is not None:  # a speaker's name, which Claude has no place for
                    notes.append(("value_removed", f"messages[{i}].name", None, None))
                refusal = message.get("refusal")
                if refusal is not None:  # Claude has no place for it either: it keeps its words, or goes
                    if message.get("content") in (None, "", []):
                        message = {**message, "content": refusal}
                        notes.append(("value_replaced", f"messages[{i}].refusal", None, "content"))
                    else:
                        notes.append(("value_removed", f"messages[{i}].refusal", None, None))
                message = {k: v for k, v in message.items() if k not in ("name", "refusal")}
            messages.append(message)
        if "messages" in kept:
            kept["messages"] = messages
        for field in HINTS:
            if kept.get(field) is not None:
                if not adjust:
                    raise _mismatch(field)
                notes.append(("value_removed", field, kept[field], None))
            kept.pop(field, None)
        return kept, notes

    def request(self, chat: dict[str, Any], provider_model: str) -> dict[str, Any]:
        """The request in Anthropic's format. A part of another shape than the chat format's is refused, as the
        provider would refuse it, never a failure of ours."""
        try:
            return self._request(chat, provider_model)
        except KeyError, TypeError, AttributeError:
            raise _invalid("A part of the request has another shape than the format's.", "messages") from None

    def _request(self, chat: dict[str, Any], provider_model: str) -> dict[str, Any]:
        system: list[dict[str, Any]] = []
        messages: list[dict[str, Any]] = []
        for i, message in enumerate(chat["messages"]):
            where = f"messages[{i}]"
            role = message.get("role")
            if role in ("system", "developer"):
                blocks = _texts(message.get("content"), where)
                if messages:  # Claude takes instructions only at the start, or in places not every model takes
                    raise _mismatch(where)
                system += blocks
            elif role == "user":
                _add(messages, "user", _user(message.get("content"), where))
            elif role == "assistant":
                said = _assistant(message, where)
                if not said:
                    raise _mismatch(where)  # Claude refuses a turn that says nothing
                _add(messages, "assistant", said)
            elif role == "tool":
                result = {"type": "tool_result", "tool_use_id": message.get("tool_call_id")}
                content = message.get("content")
                result["content"] = content if isinstance(content, str) else _texts(content, where)
                _add(messages, "user", [result])
            else:
                raise _mismatch(f"{where}.role")
        limit = chat.get("max_completion_tokens") or chat.get("max_tokens")
        if limit is None:
            raise _invalid("Anthropic needs an output limit. Set max_completion_tokens.", "max_completion_tokens")
        sent: dict[str, Any] = {"model": provider_model, "max_tokens": limit, "messages": messages}
        if system:
            sent["system"] = system
        if self._geo is not None:
            sent["inference_geo"] = self._geo
        if chat.get("stream"):
            sent["stream"] = True
        stop = chat.get("stop")
        if stop is not None:
            sent["stop_sequences"] = [stop] if isinstance(stop, str) else stop
        if chat.get("tools"):
            sent["tools"] = [_tool(t, f"tools[{i}]") for i, t in enumerate(chat["tools"])]
        choice = _choice(chat.get("tool_choice"), chat.get("parallel_tool_calls"))
        if choice is not None:
            sent["tool_choice"] = choice
        output: dict[str, Any] = {}
        effort = chat.get("reasoning_effort")
        if effort == "none":
            sent["thinking"] = {"type": "disabled"}
        elif effort is not None:
            sent["thinking"], output["effort"] = {"type": "adaptive"}, effort
        fmt = chat.get("response_format") or {}
        if fmt.get("type") == "json_schema":
            output["format"] = {"type": "json_schema", "schema": (fmt.get("json_schema") or {}).get("schema")}
        if output:
            sent["output_config"] = output
        return sent

    def reply(self, data: object, sent: dict[str, Any]) -> Answer:
        try:
            if not isinstance(data, dict) or data.get("type") != "message":
                raise ValueError("an answer of another shape")
            content = data["content"]
            if not isinstance(content, list):
                raise ValueError("no content")
            text, calls = [], []
            for block in content:
                kind = block["type"]
                if kind == "text":
                    text.append(_str(block["text"]))
                elif kind == "tool_use":
                    if not isinstance(block["input"], dict):
                        raise ValueError("tool input that is not an object")
                    calls.append(_call(block["id"], block["name"], json.dumps(block["input"], ensure_ascii=False)))
                elif kind not in ("thinking", "redacted_thinking"):
                    raise ValueError("a block the chat format cannot say")
            finish = _finish(data.get("stop_reason"))
            usage = _usage(data["usage"])
            message: dict[str, Any] = {"role": "assistant", "content": "".join(text) if text else None}
            if calls:
                message["tool_calls"] = calls
            body = {
                "id": _str(data["id"]),
                "object": "chat.completion",
                "created": int(time.time()),
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": usage.shown(),
            }
            sendable(body)
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None
        return Answer(body, usage, (finish,))

    def reader(self) -> MessagesStream:
        return MessagesStream()

    def error(self, status: int, headers: Mapping[str, str]) -> GatewayError:
        if status == 529:  # Anthropic is overloaded for a moment
            return error_for(429, headers)
        return error_for(status, headers)


class MessagesStream:
    """One stream of Messages events, read in order, as chat.completion.chunk parts. It remembers what the events
    give only once: the answer's name and input counts at the start, and which block is which tool call."""

    def __init__(self) -> None:
        self._id, self._created = "", int(time.time())
        self._start: dict[str, Any] = {}
        self._tools: dict[int, int] = {}  # a block's index, and its place among the tool calls
        self._argued: set[int] = set()  # the blocks whose tool call got some of its arguments

    def piece(self, data: object) -> Piece:
        try:
            if not isinstance(data, dict):
                raise ValueError("a part of another shape")
            kind = data.get("type")
            if kind == "error":
                error = data.get("error")
                if isinstance(error, dict) and error.get("type") in BUSY:
                    raise GatewayError("provider_busy", retry_after=1)  # a stream says no wait: the least, as a 429
                raise GatewayError("provider_error", message=UNREADABLE)
            if kind == "message_start":
                message = data["message"]
                self._id, self._start = _str(message["id"]), message["usage"]
                _usage({**self._start, "output_tokens": 0})  # counts that can be read, or none at all
                return self._part([{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}])
            if kind == "content_block_start":
                block, index = data["content_block"], count(data["index"])
                if block["type"] == "tool_use":
                    self._tools[index] = place = len(self._tools)
                    call = {"index": place, **_call(block["id"], block["name"], "")}
                    return self._part([_delta({"tool_calls": [call]})], len(_str(block["name"]).encode()))
                if block["type"] not in ("text", "thinking", "redacted_thinking"):
                    raise ValueError("a block the chat format cannot say")
                return self._part([])
            if kind == "content_block_delta":
                delta, index = data["delta"], count(data["index"])
                if delta["type"] == "text_delta":
                    words = _str(delta["text"])
                    return self._part([_delta({"content": words})], len(words.encode()))
                if delta["type"] == "input_json_delta":
                    given = _str(delta["partial_json"])
                    if given:
                        self._argued.add(index)
                    call = {"index": self._tools[index], "function": {"arguments": given}}
                    return self._part([_delta({"tool_calls": [call]})], len(given.encode()))
                return self._part([])  # reasoning, its signature, and citations stay with Anthropic
            if kind == "content_block_stop":
                index = count(data["index"])
                if index in self._tools and index not in self._argued:  # no arguments: an empty object, as Claude's
                    call = {
                        "index": self._tools[index],
                        "function": {"arguments": "{}"},
                    }  # libraries and a whole answer
                    return self._part([_delta({"tool_calls": [call]})], 2)
                return self._part([])
            if kind == "message_delta":
                finish = _finish(data["delta"].get("stop_reason"))
                counts = data.get("usage") or {}
                if not isinstance(counts, dict):
                    raise ValueError("usage of another shape")
                if counts.get("output_tokens") is None:  # the start's is a placeholder: no exact cost without it
                    raise ValueError("no output count")
                # The last counts win, but an input count left empty keeps what the start said.
                usage = _usage({**self._start, **{k: v for k, v in counts.items() if v is not None}})
                return Piece(self._body([{"index": 0, "delta": {}, "finish_reason": finish}]), usage, 0, last=False)
            if kind == "message_stop":
                return Piece(self._body([]), None, 0, last=True)
            return self._part([])  # ping, a block's end, and events added later
        except KeyError, TypeError, ValueError, AttributeError, OverflowError:
            raise GatewayError("provider_error", message=UNREADABLE) from None

    def _part(self, choices: list[dict[str, Any]], text_bytes: int = 0) -> Piece:
        return Piece(self._body(choices), None, text_bytes, last=False)

    def _body(self, choices: list[dict[str, Any]]) -> dict[str, Any]:
        body = {"id": self._id, "object": "chat.completion.chunk", "created": self._created, "choices": choices}
        sendable(body)
        return body


def _delta(delta: dict[str, Any]) -> dict[str, Any]:
    return {"index": 0, "delta": delta, "finish_reason": None}


def _str(given: object) -> str:
    if not isinstance(given, str):
        raise ValueError("not text")
    return given


def _call(call_id: object, name: object, arguments: str) -> dict[str, Any]:
    return {"id": _str(call_id), "type": "function", "function": {"name": _str(name), "arguments": arguments}}


def _finish(reason: object) -> str:
    """Our finish reason. One that is not in the list has no meaning the caller could rely on."""
    if not isinstance(reason, str) or reason not in FINISHES:
        raise ValueError("a finish reason without a meaning in the chat format")
    return FINISHES[reason]


def _usage(given: object) -> Usage:
    """Counts as the Gateway keeps them: input with what came from the cache and what went into it."""
    if not isinstance(given, dict):
        raise ValueError("no usage")
    fresh, output = count(given.get("input_tokens")), count(given.get("output_tokens"))
    read = count(given.get("cache_read_input_tokens") or 0)
    written = count(given.get("cache_creation_input_tokens") or 0)
    details = given.get("output_tokens_details") or {}
    if not isinstance(details, dict):
        raise ValueError("details of another shape")
    thinking = count(details.get("thinking_tokens") or 0)
    if thinking > output:
        raise ValueError("token counts that do not add up")
    return Usage(fresh + read + written, read, output, thinking, cache_write_tokens=written)


def _add(messages: list[dict[str, Any]], role: str, blocks: list[dict[str, Any]]) -> None:
    """One message after another of the same role become one, as Anthropic reads them: results of several tool
    calls then answer in one message, as it asks."""
    if messages and messages[-1]["role"] == role and isinstance(messages[-1]["content"], list):
        messages[-1]["content"] = messages[-1]["content"] + blocks
    else:
        messages.append({"role": role, "content": blocks})


def _texts(content: object, where: str) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list) and all(isinstance(p, dict) and p.get("type") == "text" for p in content):
        return [{"type": "text", "text": p.get("text")} for p in content]
    raise _mismatch(f"{where}.content")


def _user(content: object, where: str) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if not isinstance(content, list):
        raise _mismatch(f"{where}.content")
    blocks = []
    for j, part in enumerate(content):
        kind = part.get("type") if isinstance(part, dict) else None
        at = f"{where}.content[{j}]"
        if kind == "text":
            blocks.append({"type": "text", "text": part.get("text")})
        elif kind == "image_url":
            blocks.append({"type": "image", "source": _source((part.get("image_url") or {}).get("url"), at, IMAGES)})
        elif kind == "file" and isinstance(part.get("file"), dict) and part["file"].get("file_data"):
            source = _source(part["file"]["file_data"], at, ("application/pdf",))
            blocks.append({"type": "document", "source": source})
        else:
            raise _mismatch(at)  # sound, and files kept elsewhere, have no way to Claude
    return blocks


def _source(url: object, where: str, kinds: tuple[str, ...]) -> dict[str, Any]:
    if isinstance(url, str) and url.startswith("data:"):
        head, _, data = url.partition(",")
        media = head.removeprefix("data:").removesuffix(";base64")
        if not head.endswith(";base64") or media not in kinds:
            raise _mismatch(where)
        return {"type": "base64", "media_type": media, "data": data}
    if isinstance(url, str) and url.startswith("https://") and kinds == IMAGES:
        return {"type": "url", "url": url}
    raise _mismatch(where)


def _assistant(message: dict[str, Any], where: str) -> list[dict[str, Any]]:
    content = message.get("content")
    blocks = [] if content in (None, "", []) else _texts(content, where)
    for k, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function") or {}
        try:
            given = json.loads(function.get("arguments") or "{}")
        except ValueError, RecursionError:
            raise _invalid("The arguments of a tool call are not JSON.", f"{where}.tool_calls[{k}]") from None
        if not isinstance(given, dict):
            raise _invalid("The arguments of a tool call must be an object.", f"{where}.tool_calls[{k}]")
        blocks.append({"type": "tool_use", "id": call.get("id"), "name": function.get("name"), "input": given})
    return blocks


def _tool(tool: dict[str, Any], where: str) -> dict[str, Any]:
    function = tool.get("function")
    if not isinstance(function, dict) or not isinstance(function.get("name"), str):
        raise _invalid("A tool needs a name.", f"{where}.function.name")
    sent: dict[str, Any] = {"name": function["name"]}
    if function.get("description") is not None:
        sent["description"] = function["description"]
    sent["input_schema"] = function.get("parameters") or {"type": "object", "properties": {}}
    if function.get("strict") is not None:
        sent["strict"] = function["strict"]
    return sent


def _choice(asked: object, parallel: object) -> dict[str, Any] | None:
    if asked is None and parallel is not False:
        return None
    if asked in (None, "auto"):
        choice: dict[str, Any] = {"type": "auto"}
    elif asked == "none":
        return {"type": "none"}
    elif asked == "required":
        choice = {"type": "any"}
    elif isinstance(asked, dict) and isinstance(asked.get("function"), dict):
        choice = {"type": "tool", "name": asked["function"].get("name")}
    else:
        raise _mismatch("tool_choice")
    if parallel is False:
        choice["disable_parallel_tool_use"] = True
    return choice
