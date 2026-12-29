"""The Worker: background work inside Control, with its own login. It saves usage records from step 1.23 on.

For now it only reports whether it is alive and whether it can reach the database and Valkey.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_control import database
from llm_control.settings import WorkerSettings
from llm_shared import valkey
from llm_shared.health import health_router


def create_worker_app(settings: WorkerSettings) -> FastAPI:
    store = valkey.connect(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await store.aclose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router(database.readiness(settings, store)))
    return app
