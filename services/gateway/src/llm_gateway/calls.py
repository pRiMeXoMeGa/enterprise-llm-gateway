"""The three operations that call a model. Each runs through the frame of nine steps."""

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request, Response
from opentelemetry.trace import Tracer

from llm_gateway.call import Call
from llm_gateway.frame import STAGES, handle
from llm_shared.logs import request_id

OPERATIONS = {"/v1/chat/completions": "chat", "/v1/responses": "responses", "/v1/embeddings": "embeddings"}


def calls_router(tracer: Tracer) -> APIRouter:
    router = APIRouter()

    def endpoint(operation: str) -> Callable[[Request], Awaitable[Response]]:
        async def call(_: Request) -> Response:
            await handle(Call(operation, request_id.get() or ""), STAGES, tracer)
            return Response(status_code=204)  # no step answers yet; step 1.19 sends the first reply

        return call

    for path, operation in OPERATIONS.items():
        router.add_api_route(path, endpoint(operation), methods=["POST"], include_in_schema=False)
    return router
