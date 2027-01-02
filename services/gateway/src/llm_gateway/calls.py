"""The operations callers use: the three that call a model, each through the frame of nine steps, and the two
that list what a key may use.

A call's steps run as a task of their own, so a stream can go on after its answer started, and steps 8 and 9 still
run after its last part. Once the body is read, the Gateway watches for the caller to leave: then the call is
stopped, and with it the model, unless the whole reply was already delivered.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request, Response
from opentelemetry.trace import Tracer
from starlette.types import Receive

from llm_gateway.call import Call
from llm_gateway.call.identify import Identifier
from llm_gateway.errors import GatewayError
from llm_gateway.frame import Stage, handle
from llm_gateway.limits import START, TimeLimits
from llm_gateway.models import usable
from llm_gateway.published import PublishedSettings
from llm_shared.ids import new_id
from llm_shared.logs import request_id

OPERATIONS = {"/v1/chat/completions": "chat", "/v1/responses": "responses", "/v1/embeddings": "embeddings"}


def client_ip(request: Request, trust_proxy: bool) -> str:
    """The caller's address: the proxy's word for it only when this copy is told to trust its proxy."""
    if trust_proxy and (forwarded := request.headers.get("x-real-ip")):
        return forwarded.strip()
    return request.client.host if request.client else ""


async def read_body(request: Request, call: Call, largest: int) -> None:
    """The body, read only up to the size limit, so a huge body costs no memory. Step 2 reads it, once the caller is
    known, and refuses one that passed the limit."""
    kept = bytearray()
    async for chunk in request.stream():
        kept += chunk
        if len(kept) > largest:
            call.too_large = True
            return
    call.body = bytes(kept)


async def _watch(receive: Receive, call: Call) -> None:
    """Waits for the caller to leave, after the body was read. Leaving after the whole reply stops nothing."""
    while (await receive())["type"] != "http.disconnect":
        pass
    if not call.delivered:
        call.stop()


class Running:
    """The calls that still run, as a stream outlives its endpoint. The Gateway waits for them when it stops."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, call: Call, steps: tuple[Stage, ...], tracer: Tracer) -> asyncio.Task[None]:
        task = asyncio.create_task(handle(call, steps, tracer))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        # Read, so an error that ended a stream after it started is not reported again as never retrieved.
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return task

    async def wait(self, seconds: float) -> None:
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=seconds)


def calls_router(
    tracer: Tracer,
    identifier: Identifier,
    published: PublishedSettings,
    trust_proxy: bool,
    steps: tuple[Stage, ...],
    largest_body: int,
    running: Running,
    limits: TimeLimits = START,
) -> APIRouter:
    router = APIRouter()

    def call_of(request: Request, operation: str) -> Call:
        return Call(
            operation,
            request_id.get() or "",
            authorization=request.headers.get("authorization", ""),
            client_ip=client_ip(request, trust_proxy),
            asked_project=request.headers.get("gateway-project"),
            asked_team=request.headers.get("gateway-team"),
            run_id=str(new_id()),
            run_id_header=request.headers.get("gateway-run-id"),
            deadline=asyncio.get_running_loop().time() + limits.whole,
        )

    def endpoint(operation: str) -> Callable[[Request], Awaitable[Response]]:
        async def call(request: Request) -> Response:
            made = call_of(request, operation)
            watching: list[asyncio.Task[None]] = []

            async def body() -> None:
                await read_body(request, made, largest_body)
                if not made.too_large:  # the request is read to its end, so what comes next is the caller leaving
                    watching.append(asyncio.create_task(_watch(request.receive, made)))

            made.read_body = body
            steps_task = running.start(made, steps, tracer)

            def stop() -> None:
                # Once only: a second cancel could land while the provider's connection is being closed, and
                # leave the model running. Both the watcher and the stream's sender may ask.
                if not made.stopped:
                    made.stopped = True
                    steps_task.cancel()

            def done(_: object) -> None:
                for w in watching:
                    w.cancel()

            made.stop = stop
            steps_task.add_done_callback(done)
            can_stream = asyncio.create_task(made.streaming.wait())
            try:
                await asyncio.wait((steps_task, can_stream), return_when=asyncio.FIRST_COMPLETED)
            except asyncio.CancelledError:
                steps_task.cancel()
                raise
            finally:
                can_stream.cancel()
            if not made.streaming.is_set():
                if steps_task.cancelled():
                    return Response(status_code=499)  # the caller left: no one reads this
                steps_task.result()  # an error is answered by the error handlers
            # Chat answers from step 1.19; the responses format and embeddings come in step 1.20.
            return made.response or Response(status_code=204)

        return call

    for path, operation in OPERATIONS.items():
        router.add_api_route(path, endpoint(operation), methods=["POST"], include_in_schema=False)

    async def models_of(request: Request) -> list[dict[str, Any]]:
        call = call_of(request, "models")
        await identifier.run(call)
        assert call.caller is not None
        return usable(published, call.caller)

    @router.get("/v1/models", include_in_schema=False)
    async def list_models(request: Request) -> dict[str, Any]:
        return {"object": "list", "data": await models_of(request)}

    @router.get("/v1/models/{name:path}", include_in_schema=False)
    async def get_model(name: str, request: Request) -> dict[str, Any]:
        found = next((m for m in await models_of(request) if m["id"] == name), None)
        if found is None:
            raise GatewayError("model_not_found")
        return found

    return router
