"""The built-in test model. It speaks OpenAI's formats, so the Gateway reaches it like any provider.

Answers are made up. A model name, or a marker in the message, makes it fail on purpose:

    test-slow       answers after SLOW_SECONDS                   [test:slow]
    test-busy       429, too many requests, try in 1 second      [test:busy]
    test-broken     500, server error                            [test:broken]
    test-cut-off    stops halfway and closes the connection      [test:cut-off]
    test-withdrawn  404, the model no longer exists              [test:withdrawn]

It has no API key: like a model on our own private network, anyone who can reach it can use it.
"""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_test_model import answers
from llm_test_model.settings import TestModelSettings

CHAT_MODELS = ("test-chat", "test-small")
EMBEDDING_MODELS = ("test-embed",)
FAILURES = {
    "test-slow": "slow",
    "test-busy": "busy",
    "test-broken": "broken",
    "test-cut-off": "cut-off",
    "test-withdrawn": "withdrawn",
}
_MARKER = re.compile(r"\[test:(slow|busy|broken|cut-off|withdrawn)\]")


class CutOff(Exception):
    """Raised on purpose: the connection closes in the middle of a reply."""


def error(status: int, kind: str, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    body = {"error": {"message": message, "type": kind, "param": None, "code": code}}
    return JSONResponse(body, status_code=status, headers=headers)


def sse(data: dict[str, Any], event: str | None = None) -> str:
    return (f"event: {event}\n" if event else "") + f"data: {json.dumps(data)}\n\n"


def create_app(settings: TestModelSettings) -> FastAPI:
    app = FastAPI(title="Test model", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(health_router({}))
    app.add_middleware(RequestIdMiddleware)

    def failure(model: str, text: str, allowed: tuple[str, ...]) -> tuple[str | None, Response | None]:
        """Which failure was asked for, or the error to send at once."""
        marker = _MARKER.search(text)
        asked = FAILURES.get(model) or (marker.group(1) if marker else None)
        if asked == "withdrawn" or (model not in allowed and model not in FAILURES):
            return None, error(404, "invalid_request_error", "model_not_found", f"The model {model} does not exist.")
        if asked == "busy":
            return None, error(
                429,
                "rate_limit_error",
                "rate_limit_exceeded",
                "The test model is busy. Try again.",
                {"retry-after": "1"},
            )
        if asked == "broken":
            return None, error(500, "server_error", "server_error", "The test model broke on purpose.")
        return asked, None

    async def wait_if_slow(asked: str | None) -> None:
        if asked == "slow":
            await asyncio.sleep(settings.slow_seconds)

    async def cut(stream: AsyncIterator[str]) -> AsyncIterator[str]:
        """Sends the first half of a reply, then closes the connection."""
        kept = [part async for part in stream]
        for part in kept[: max(1, len(kept) // 2)]:
            yield part
        raise CutOff("The test model stops this reply halfway, on purpose.")

    @app.get("/v1/models")
    async def list_models() -> dict[str, Any]:
        names = (*CHAT_MODELS, *EMBEDDING_MODELS, *FAILURES)
        return {
            "object": "list",
            "data": [{"id": n, "object": "model", "created": 0, "owned_by": "test-model"} for n in names],
        }

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Response:
        body = await request.json()
        model, stream = str(body.get("model", "")), bool(body.get("stream"))
        text = "\n".join(answers.text_of(m.get("content")) for m in body.get("messages", []))
        asked, refused = failure(model, text, CHAT_MODELS)
        if refused:
            return refused
        await wait_if_slow(asked)
        last = answers.text_of((body.get("messages") or [{}])[-1].get("content"))
        words, limited = answers.parts(
            answers.answer_for(last), body.get("max_completion_tokens") or body.get("max_tokens")
        )
        reply, finish = "".join(words), "length" if limited else "stop"
        used = {"prompt_tokens": answers.tokens(text), "completion_tokens": answers.tokens(reply)}
        usage = {
            **used,
            "total_tokens": sum(used.values()),
            "prompt_tokens_details": {"cached_tokens": 0},
            "completion_tokens_details": {"reasoning_tokens": 0},
        }
        common = {"id": f"chatcmpl-{answers.fingerprint(text)[:24]}", "created": int(time.time()), "model": model}

        if not stream:
            result = {
                **common,
                "object": "chat.completion",
                "usage": usage,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": reply, "refusal": None},
                        "finish_reason": finish,
                        "logprobs": None,
                    }
                ],
            }
            if asked == "cut-off":
                full = json.dumps(result)

                async def half() -> AsyncIterator[str]:
                    yield full[: len(full) // 2]
                    raise CutOff("The test model stops this reply halfway, on purpose.")

                return StreamingResponse(half(), media_type="application/json")
            return JSONResponse(result)

        async def chunks() -> AsyncIterator[str]:
            chunk = {**common, "object": "chat.completion.chunk"}
            for i, word in enumerate(words):
                delta = {"role": "assistant", "content": word} if i == 0 else {"content": word}
                yield sse({**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]})
            yield sse({**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
            if (body.get("stream_options") or {}).get("include_usage"):
                yield sse({**chunk, "choices": [], "usage": usage})
            yield "data: [DONE]\n\n"

        return StreamingResponse(cut(chunks()) if asked == "cut-off" else chunks(), media_type="text/event-stream")

    @app.post("/v1/responses")
    async def responses(request: Request) -> Response:
        body = await request.json()
        model, given = str(body.get("model", "")), body.get("input", "")
        items = given if isinstance(given, list) else [{"content": given}]
        texts = [answers.text_of(i.get("content")) for i in items if isinstance(i, dict)]
        if isinstance(body.get("instructions"), str):  # counted as a chat counts its system message
            texts.insert(0, body["instructions"])
        text = "\n".join(texts)
        asked, refused = failure(model, text, CHAT_MODELS)
        if refused:
            return refused
        await wait_if_slow(asked)
        last = answers.text_of(items[-1].get("content")) if items else ""
        words, limited = answers.parts(answers.answer_for(last), body.get("max_output_tokens"))
        reply, key = "".join(words), answers.fingerprint(text)[:24]
        usage = {
            "input_tokens": answers.tokens(text),
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": answers.tokens(reply),
            "output_tokens_details": {"reasoning_tokens": 0},
        }
        usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]  # type: ignore[operator]
        message = {
            "type": "message",
            "id": f"msg_{key}",
            "status": "completed",
            "role": "assistant",
            "content": [{"type": "output_text", "text": reply, "annotations": []}],
        }
        result = {
            "id": f"resp_{key}",
            "object": "response",
            "created_at": int(time.time()),
            "model": model,
            "status": "incomplete" if limited else "completed",
            "incomplete_details": {"reason": "max_output_tokens"} if limited else None,
            "output": [message],
            "usage": usage,
            "error": None,
            "instructions": None,
            "metadata": {},
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "store": False,
            "temperature": None,
            "top_p": None,
            "text": {"format": {"type": "text"}},
        }
        if not body.get("stream"):
            return JSONResponse(result)

        async def events() -> AsyncIterator[str]:
            """The events OpenAI sends for one answer, in its order, each numbered."""
            start = {**result, "status": "in_progress", "incomplete_details": None, "output": [], "usage": None}
            item = {**message, "status": "in_progress", "content": []}
            part = {"type": "output_text", "text": "", "annotations": []}
            where = {"item_id": message["id"], "output_index": 0, "content_index": 0}
            end = "response.incomplete" if limited else "response.completed"
            given: list[dict[str, Any]] = [
                {"type": "response.created", "response": start},
                {"type": "response.in_progress", "response": start},
                {"type": "response.output_item.added", "output_index": 0, "item": item},
                {"type": "response.content_part.added", **where, "part": part},
                *({"type": "response.output_text.delta", **where, "delta": w, "logprobs": []} for w in words),
                {"type": "response.output_text.done", **where, "text": reply, "logprobs": []},
                {"type": "response.content_part.done", **where, "part": {**part, "text": reply}},
                {"type": "response.output_item.done", "output_index": 0, "item": message},
                {"type": end, "response": result},
            ]
            for n, data in enumerate(given):
                yield sse({**data, "sequence_number": n}, str(data["type"]))

        return StreamingResponse(cut(events()) if asked == "cut-off" else events(), media_type="text/event-stream")

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> Response:
        body = await request.json()
        model, given = str(body.get("model", "")), body.get("input", "")
        texts = [given] if isinstance(given, str) else list(given)
        if not all(isinstance(t, str) for t in texts):
            return error(400, "invalid_request_error", "invalid_input", "The test model accepts text only.")
        asked, refused = failure(model, " ".join(texts), EMBEDDING_MODELS)
        if refused:
            return refused
        await wait_if_slow(asked)
        size = int(body.get("dimensions") or 8)
        if not 1 <= size <= 3072:
            return error(400, "invalid_request_error", "invalid_dimensions", "dimensions must be from 1 to 3072.")
        as_text = body.get("encoding_format") == "base64"
        data = []
        for i, t in enumerate(texts):
            vector = answers.embedding(t, size)
            data.append(
                {"object": "embedding", "index": i, "embedding": answers.as_base64(vector) if as_text else vector}
            )
        used = sum(answers.tokens(t) for t in texts)
        return JSONResponse(
            {"object": "list", "data": data, "model": model, "usage": {"prompt_tokens": used, "total_tokens": used}}
        )

    return app
