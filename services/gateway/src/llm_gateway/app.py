"""The Gateway application. AI calls arrive here from step 1.19 on."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_gateway.settings import GatewaySettings
from llm_shared import valkey
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.secret_store import open_store, readiness_check


def create_app(settings: GatewaySettings) -> FastAPI:
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await store.aclose()

    app = FastAPI(title="Gateway API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router({"valkey": valkey.ping_check(store), "secret_store": readiness_check(secrets)}))
    app.add_middleware(RequestIdMiddleware)
    return app
