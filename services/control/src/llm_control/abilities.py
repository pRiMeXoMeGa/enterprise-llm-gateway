"""What a model can do, found out with small real calls, not only copied from the provider's documents.

Each ability gets one short call with the feature in it. It works only when the answer shows the model used it: a
model that ignores a picture, a document, a tool or a format still answers, so the answer itself is checked. A
refused feature (400) means it is not possible; any other failure means the test failed. Nothing of an answer is
stored: only the result and measured numbers.
"""

import asyncio
import base64
import json
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import SecretStr

from llm_control.connection import Answer, ProviderCalls, Reply, Target

Result = Literal["works", "limited", "not_possible", "failed"]


@dataclass(frozen=True)
class Tested:
    ability: str
    result: Result
    details: dict[str, Any] = field(default_factory=dict)
    measured_ms: int | None = None


@dataclass(frozen=True)
class Findings:
    tests: list[Tested]
    withdrawn: bool  # the provider says the model no longer exists


def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A small picture of one colour, made here so no file is needed."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def _pdf(word: str) -> bytes:
    """A one-page document that says one word, made here so no file is needed."""
    text = f"BT /F1 24 Tf 72 720 Td ({word}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(text)).encode() + b" >>\nstream\n" + text + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    table = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF\n".encode()
    return bytes(out)


RED = "data:image/png;base64," + base64.b64encode(_png(16, 16, (220, 20, 20))).decode()
FRUIT = "pineapple"
DOCUMENT = "data:application/pdf;base64," + base64.b64encode(_pdf(FRUIT.upper())).decode()
TOOL = {
    "type": "function",
    "function": {
        "name": "time_in_city",
        "description": "Gives the time in a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
            "additionalProperties": False,
        },
    },
}
FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "colour",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"colour": {"type": "string"}},
            "required": ["colour"],
            "additionalProperties": False,
        },
    },
}


def _content(reply: Reply) -> str:
    try:
        text = reply.data["choices"][0]["message"].get("content")
    except KeyError, IndexError, TypeError, AttributeError:
        return ""
    return text if isinstance(text, str) else ""


def _withdrawn(reply: Reply) -> bool:
    """The provider says the model is gone. A plain 404 is not enough: it can also mean a wrong address."""
    error = reply.data.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return reply.status == 410 or (reply.status == 404 and code == "model_not_found")


def _outcome(reply: Reply | Answer, worked: bool) -> Result:
    if isinstance(reply, Answer):
        return "failed"
    if reply.status == 200:
        return "works" if worked else "not_possible"
    return "not_possible" if reply.status in (400, 422) else "failed"


class AbilityTests:
    def __init__(self, calls: ProviderCalls) -> None:
        self._calls = calls

    async def run(self, target: Target, secret: SecretStr | None, model: str, kind: str) -> Findings:
        if kind == "embedding":
            return await self._embedding(target, secret, model)
        if kind != "chat":
            return Findings([Tested(kind, "not_possible", {"planned": "release 2"})], False)
        limit = "max_tokens" if target.connection_type == "openai_compatible" else "max_completion_tokens"

        def chat(text: str | list[dict[str, Any]], tokens: int = 40, **extra: Any) -> dict[str, Any]:
            return {"model": model, "messages": [{"role": "user", "content": text}], limit: tokens, **extra}

        first = await self._calls.ask(target, secret, "/chat/completions", chat("Say OK.", 5))
        if isinstance(first, Reply) and _withdrawn(first):
            return Findings([Tested("chat", "failed", {"withdrawn": True})], True)
        chat_works = isinstance(first, Reply) and first.status == 200 and "choices" in first.data
        tests = [Tested("chat", _outcome(first, chat_works), measured_ms=_ms(first))]
        if not chat_works:
            return Findings(tests, False)

        streamed, tools, images, documents, formatted, thinking = await asyncio.gather(
            self._calls.first_words(target, secret, chat("Say OK.", 5)),
            self._calls.ask(
                target,
                secret,
                "/chat/completions",
                chat("What time is it in Dubai?", 60, tools=[TOOL], tool_choice="required"),
            ),
            self._calls.ask(
                target,
                secret,
                "/chat/completions",
                chat(
                    [
                        {"type": "text", "text": "Which colour fills this picture? Answer with one word."},
                        {"type": "image_url", "image_url": {"url": RED}},
                    ]
                ),
            ),
            self._calls.ask(
                target,
                secret,
                "/chat/completions",
                chat(
                    [
                        {"type": "text", "text": "Which fruit does this document name? Answer with one word."},
                        {"type": "file", "file": {"filename": "note.pdf", "file_data": DOCUMENT}},
                    ]
                ),
            ),
            self._calls.ask(target, secret, "/chat/completions", chat("Name one colour.", 60, response_format=FORMAT)),
            self._calls.ask(
                target, secret, "/chat/completions", chat("What is 17 times 23?", 400, reasoning_effort="low")
            ),
        )
        tests += [
            Tested(
                "streaming",
                _outcome(streamed, isinstance(streamed, Reply) and streamed.data.get("streamed") is True),
                {"first_words_ms": streamed.took_ms} if isinstance(streamed, Reply) and streamed.took_ms else {},
                _ms(streamed),
            ),
            Tested("tools", _outcome(tools, _used_a_tool(tools)), measured_ms=_ms(tools)),
            Tested("images", _outcome(images, _says(images, "red")), measured_ms=_ms(images)),
            Tested("documents", _outcome(documents, _says(documents, FRUIT)), measured_ms=_ms(documents)),
            Tested("structured_output", _outcome(formatted, _follows(formatted)), measured_ms=_ms(formatted)),
            Tested("reasoning_levels", _outcome(thinking, _thought(thinking)), measured_ms=_ms(thinking)),
            Tested("audio", "not_possible", {"planned": "release 2"}),
        ]
        return Findings(tests, False)

    async def _embedding(self, target: Target, secret: SecretStr | None, model: str) -> Findings:
        reply = await self._calls.ask(target, secret, "/embeddings", {"model": model, "input": "A short test."})
        if isinstance(reply, Reply) and _withdrawn(reply):
            return Findings([Tested("embeddings", "failed", {"withdrawn": True})], True)
        size = 0
        if isinstance(reply, Reply):
            try:
                size = len(reply.data["data"][0]["embedding"])
            except KeyError, IndexError, TypeError:
                size = 0
        details = {"dimensions": size} if size else {}
        return Findings([Tested("embeddings", _outcome(reply, size > 0), details, _ms(reply))], False)


def _ms(reply: Reply | Answer) -> int | None:
    return reply.took_ms if isinstance(reply, Reply) else None


def _says(reply: Reply | Answer, word: str) -> bool:
    return isinstance(reply, Reply) and word in _content(reply).lower()


def _used_a_tool(reply: Reply | Answer) -> bool:
    if not isinstance(reply, Reply):
        return False
    try:
        return bool(reply.data["choices"][0]["message"].get("tool_calls"))
    except KeyError, IndexError, TypeError, AttributeError:
        return False


def _follows(reply: Reply | Answer) -> bool:
    if not isinstance(reply, Reply):
        return False
    try:
        found = json.loads(_content(reply))
    except ValueError:
        return False
    return isinstance(found, dict) and isinstance(found.get("colour"), str) and set(found) == {"colour"}


def _thought(reply: Reply | Answer) -> bool:
    if not isinstance(reply, Reply):
        return False
    try:
        return int(reply.data["usage"]["completion_tokens_details"]["reasoning_tokens"]) > 0
    except KeyError, TypeError, ValueError:
        return False
