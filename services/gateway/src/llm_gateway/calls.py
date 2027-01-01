"""The operations callers use: the three that call a model, each through the frame of nine steps, and the two
that list what a key may use."""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request, Response
from opentelemetry.trace import Tracer

from llm_gateway.call import Call
from llm_gateway.call.identify import Identifier
from llm_gateway.errors import GatewayError
from llm_gateway.frame import handle, stages
from llm_gateway.models import usable
from llm_gateway.published import PublishedSettings
from llm_shared.logs import request_id

OPERATIONS = {"/v1/chat/completions": "chat", "/v1/responses": "responses", "/v1/embeddings": "embeddings"}


def client_ip(request: Request, trust_proxy: bool) -> str:
    """The caller's address: the proxy's word for it only when this copy is told to trust its proxy."""
    if trust_proxy and (forwarded := request.headers.get("x-real-ip")):
        return forwarded.strip()
    return request.client.host if request.client else ""


def calls_router(tracer: Tracer, identifier: Identifier, published: PublishedSettings, trust_proxy: bool) -> APIRouter:
    router = APIRouter()
    steps = stages(identifier)

    def call_of(request: Request, operation: str) -> Call:
        return Call(
            operation,
            request_id.get() or "",
            authorization=request.headers.get("authorization", ""),
            client_ip=client_ip(request, trust_proxy),
            asked_project=request.headers.get("gateway-project"),
            asked_team=request.headers.get("gateway-team"),
        )

    def endpoint(operation: str) -> Callable[[Request], Awaitable[Response]]:
        async def call(request: Request) -> Response:
            await handle(call_of(request, operation), steps, tracer)
            return Response(status_code=204)  # no step answers yet; step 1.19 sends the first reply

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
