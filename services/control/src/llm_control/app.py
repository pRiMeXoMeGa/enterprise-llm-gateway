"""The Control application: the API behind the admin website. Its operations arrive from step 1.05 on."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_control.database import Database, readiness
from llm_control.settings import ControlSettings
from llm_shared import valkey
from llm_shared.errors import install_error_handlers
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.secret_store import open_store, readiness_check


def create_app(settings: ControlSettings) -> FastAPI:
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=True)
    db = Database(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await store.aclose()
        db.close()

    app = FastAPI(title="Control API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router({**readiness(db, store), "secret_store": readiness_check(secrets)}))

    @app.get("/api/v1/stand-ins")
    async def list_stand_ins() -> dict[str, list[str]]:
        # Open to everyone until sign-in exists. Step 1.12 limits it to administrators.
        return {"stand_ins": settings.stand_ins()}

    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    return app
