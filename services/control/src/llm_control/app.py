"""The Control application: the API behind the admin website. Its operations arrive from step 1.05 on."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_control import database
from llm_control.settings import ControlSettings
from llm_shared import valkey
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware


def create_app(settings: ControlSettings) -> FastAPI:
    store = valkey.connect(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await store.aclose()

    app = FastAPI(title="Control API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router(database.readiness(settings, store)))
    app.add_middleware(RequestIdMiddleware)
    return app
