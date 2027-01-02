"""The operations callers use: the three that call a model, each through the frame of nine steps, and the two
that list what a key may use."""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request, Response
from opentelemetry.trace import Tracer

from llm_gateway.call import Call
from llm_gateway.call.identify import Identifier
from llm_gateway.errors import GatewayError
from llm_gateway.frame import Stage, handle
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


def calls_router(
    tracer: Tracer,
    identifier: Identifier,
    published: PublishedSettings,
    trust_proxy: bool,
    steps: tuple[Stage, ...],
    largest_body: int,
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
        )

    def endpoint(operation: str) -> Callable[[Request], Awaitable[Response]]:
        async def call(request: Request) -> Response:
            made = call_of(request, operation)

            async def body() -> None:
                await read_body(request, made, largest_body)

            made.read_body = body
            await handle(made, steps, tracer)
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
