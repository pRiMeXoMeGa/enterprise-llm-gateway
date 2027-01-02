"""Step 7 of a call: send the reply, part by part when streaming.

The reply is the provider's answer in our format, named by the model that was asked for, with the `gateway` part:
request ID, run ID, model, provider, region, attempts, fallback, the exact cost and every warning.

A stream is passed on part by part as it comes. The choices that end in a part wait until the provider's counts
arrive, so the last part can carry the `gateway` part with the exact cost: the usage part when the caller asked for
it with include_usage, otherwise the last part with a finish reason. A stream that falls silent, breaks or is cut
off ends with an error part, the way OpenAI's libraries read one, and no [DONE]; so does one whose caller stops
reading until the end of the whole request, and a few seconds later its connection is closed. A caller who leaves
stops it. When
a stream ends before the provider's counts, what was used is counted from the text passed on, and the cost is then
not complete.
"""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi.responses import JSONResponse, StreamingResponse
from starlette.types import Receive, Scope, Send

from llm_gateway.adapters import Answer, Piece, Usage
from llm_gateway.adapters.openai_responses import shown as shown_responses
from llm_gateway.adapters.registry import ADAPTERS, FORMATS
from llm_gateway.adapters.translate import (
    chat_of_response,
    chat_of_responses_stream,
    response_of_chat,
    responses_of_chat_stream,
)
from llm_gateway.call import Call
from llm_gateway.call.check import tokens_in
from llm_gateway.chat_request import ChatRequest
from llm_gateway.errors import GatewayError, body_of
from llm_gateway.limits import START, TimeLimits
from llm_gateway.pricing import price_in_force, priced
from llm_gateway.published import PublishedSettings

WAITING = 64  # parts waiting for a slow caller, after which the provider's parts wait too
STREAM_GRACE = 5.0  # seconds after the whole request's end, for the last part to reach the caller
NO_COUNTS = "The provider's answer had no token counts, so its cost is unknown."


class Replier:
    def __init__(self, published: PublishedSettings, region: str, limits: TimeLimits = START) -> None:
        self._published, self._region, self._silence = published, region, limits.silence

    async def run(self, call: Call) -> None:
        if call.model is None or call.deployment is None or call.caller is None:
            return
        if call.events is not None:
            await self._stream(call)
        elif call.answer is not None:
            self._price(call, call.answer.usage)
            own, usage = FORMATS[call.operation], call.answer.usage
            body = call.answer.body
            if call.speaks != own:
                body = (
                    response_of_chat(body) if own == "responses" else {**chat_of_response(body), "usage": usage.shown()}
                )
            if own == "responses":
                body = {**body, "usage": shown_responses(usage)}
            body = {**body, "model": call.model["name"], "gateway": self._gateway(call)}
            call.response = JSONResponse(body, headers={"Gateway-Model": call.model["name"]})

    def _price(self, call: Call, usage: Usage) -> None:
        assert call.model is not None and call.deployment is not None and call.caller is not None
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        lines = price_in_force(snapshot, call.model["id"], call.deployment["service_tier"], datetime.now(UTC))
        call.cost = priced(lines, usage)

    def _gateway(self, call: Call) -> dict[str, Any]:
        assert call.model is not None and call.cost is not None
        return {
            "request_id": call.request_id,
            "run_id": call.run_id,
            "model": call.model["name"],
            "provider": call.model["provider"],
            "region": self._region,
            "attempts": call.attempts,
            "used_fallback": False,
            "cost": call.cost.shown(),
            "warnings": call.warnings,
        }

    async def _stream(self, call: Call) -> None:
        assert call.events is not None and call.model is not None
        own, events = FORMATS[call.operation], call.events
        pipe = Pipe(call.deadline)
        call.response = Timed(
            call.deadline + STREAM_GRACE,
            _send(pipe, call),
            media_type="text/event-stream",
            headers={"Gateway-Model": call.model["name"], "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        call.streaming.set()
        seen = Seen(self._pieces(call))  # the provider's own parts, so its counts are known even if cut off after
        pieces = seen.each()
        if call.speaks != own:
            pieces = responses_of_chat_stream(pieces) if own == "responses" else chat_of_responses_stream(pieces)
        try:
            if own == "responses":
                await self._responses(call, pipe, seen, pieces)
            else:
                await self._chat(call, pipe, seen, pieces)
        except Exception as e:
            error = e if isinstance(e, GatewayError) else GatewayError("gateway_error")
            shown_error = body_of(error, call.request_id)
            if own == "responses":
                fields = {"code": error.code, "message": error.message, "param": error.param}
                pipe.end(_named({"type": "error", "sequence_number": seen.number + 1, **fields, **shown_error}))
            else:
                pipe.end(_event(shown_error))
            raise
        finally:
            pipe.end()  # a reader always comes to an end, also when this step was stopped
            if call.answer is None:  # counted before closing, which a second stop could interrupt
                counted = seen.usage or Usage(call.input_estimate, 0, tokens_in(seen.text), 0, estimated=True)
                call.answer = Answer({}, counted, ())
                self._price(call, counted)
            await events.aclose()  # before the end, this tells the provider to stop

    async def _pieces(self, call: Call) -> AsyncIterator[Piece]:
        """The provider's parts in its own format, each within the silence limit, up to its last."""
        assert call.events is not None and call.account is not None and call.speaks is not None
        adapter = ADAPTERS[call.account["connection_type"]][call.speaks]
        loop = asyncio.get_running_loop()
        piece = call.first_piece
        while piece is not None:
            yield piece
            if piece.last:
                return
            data = await call.events.next(min(loop.time() + self._silence, call.deadline))
            piece = None if data is None else adapter.piece(data)

    async def _chat(self, call: Call, pipe: Pipe, seen: Seen, pieces: AsyncIterator[Piece]) -> None:
        assert call.model is not None
        name = call.model["name"]
        options = call.request.stream_options if isinstance(call.request, ChatRequest) else None
        with_usage = bool(options and options.include_usage)
        held: list[dict[str, Any]] = []  # the choices that ended, each in its part, until the counts come
        first: dict[str, Any] | None = None
        async for piece in pieces:
            first = first or {**piece.body, "model": name}
            going = [c for c in piece.body["choices"] if c.get("finish_reason") is None]
            ending = [c for c in piece.body["choices"] if c.get("finish_reason") is not None]
            if going:  # passed on at once, so the text of every choice stays in its order
                await pipe.put(_event({**piece.body, "model": name, "choices": going}))
            if ending:
                held.append({**piece.body, "model": name, "choices": ending})
        if seen.usage is None or first is None:
            raise GatewayError("provider_error", message=NO_COUNTS)
        call.answer = Answer({}, seen.usage, tuple(str(c.get("finish_reason")) for p in held for c in p["choices"]))
        self._price(call, seen.usage)
        gateway = self._gateway(call)
        if with_usage:
            held.append({**(held[0] if held else first), "choices": [], "usage": seen.usage.shown()})
        elif not held:
            held.append({**first, "choices": []})
        held[-1] = {**held[-1], "gateway": gateway}
        for part in held:
            await pipe.put(_event(part))
        pipe.end(b"data: [DONE]\n\n")

    async def _responses(self, call: Call, pipe: Pipe, seen: Seen, pieces: AsyncIterator[Piece]) -> None:
        """Each event passed on as it comes, named by the model asked for. The last, response.completed or
        response.incomplete, has the provider's counts and carries the gateway part."""
        assert call.model is not None
        name = call.model["name"]
        async for piece in pieces:
            body = piece.body
            if type(number := body.get("sequence_number")) is int:
                seen.number = number  # of the events as the caller reads them
            if "response" in body:
                body = {**body, "response": {**body["response"], "model": name}}
            if piece.last:
                assert piece.usage is not None  # the adapter refuses a last event without counts
                call.answer = Answer({}, piece.usage, (str(body["response"]["status"]),))
                self._price(call, piece.usage)
                final = {**body["response"], "usage": shown_responses(piece.usage), "gateway": self._gateway(call)}
                pipe.end(_named({**body, "response": final}))
                return
            await pipe.put(_named(body))
        raise GatewayError("provider_error", message="The provider's stream ended before the answer was complete.")


class Seen:
    """What the provider sent so far: its text and its counts; and the number of the last event passed on."""

    usage: Usage | None

    def __init__(self, pieces: AsyncIterator[Piece]) -> None:
        self._pieces, self.text, self.usage, self.number = pieces, 0, None, -1

    async def each(self) -> AsyncIterator[Piece]:
        async for piece in self._pieces:
            self.text += piece.text_bytes
            self.usage = piece.usage or self.usage
            yield piece


class Timed(StreamingResponse):
    """A stream that ends by `until`, also when its caller keeps the connection open without reading: the server then
    closes the connection, so nothing stays held for them."""

    def __init__(self, until: float, content: AsyncIterator[bytes], **given: Any) -> None:
        super().__init__(content, **given)
        self._until = until

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout_at(self._until):
                await super().__call__(scope, receive, send)


class Pipe:
    """The parts on their way to the caller. At most WAITING wait for a slow caller; then this step waits too, but
    only until the end of the whole request. Its end always gets through, also when the caller reads nothing."""

    def __init__(self, deadline: float) -> None:
        self._deadline, self._parts = deadline, asyncio.Queue[bytes | None]()
        self._room, self._ended = asyncio.Event(), False
        self._room.set()

    async def put(self, part: bytes) -> None:
        try:
            async with asyncio.timeout_at(self._deadline):
                while self._parts.qsize() >= WAITING:
                    self._room.clear()
                    await self._room.wait()
        except TimeoutError:
            raise GatewayError("timeout", message="The caller did not read the reply in time.") from None
        self._parts.put_nowait(part)

    def end(self, last: bytes | None = None) -> None:
        if not self._ended:
            self._ended = True
            if last is not None:
                self._parts.put_nowait(last)
            self._parts.put_nowait(None)

    async def get(self) -> bytes | None:
        part = await self._parts.get()
        self._room.set()
        return part


def _event(data: dict[str, Any]) -> bytes:
    return b"data: " + json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n\n"


def _named(data: dict[str, Any]) -> bytes:
    """An event of the Responses format, with its type on the event line as OpenAI sends it."""
    return f"event: {data['type']}\n".encode() + _event(data)


async def _send(pipe: Pipe, call: Call) -> AsyncIterator[bytes]:
    """What the caller reads. If they leave before the end, the call is stopped, and with it the model."""
    try:
        while (part := await pipe.get()) is not None:
            yield part
        call.delivered = True
    finally:
        if not call.delivered:
            call.stop()


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
