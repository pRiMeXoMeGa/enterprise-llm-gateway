"""The Gateway application. AI calls arrive here from step 1.19 on."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_gateway.published import PublishedSettings
from llm_gateway.settings import GatewaySettings
from llm_shared import valkey
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.published_settings import Verifier
from llm_shared.secret_store import open_store, readiness_check


def create_app(settings: GatewaySettings) -> FastAPI:
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=False)
    verifier = Verifier(settings.settings_public_key.get_secret_value().splitlines())
    published = PublishedSettings(verifier, settings.settings_folder, settings.gateway_name)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        published.load_from_disk()  # before Valkey, so a restart works while Valkey is away
        following = asyncio.create_task(published.follow(store))
        yield
        following.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await following
        await store.aclose()

    app = FastAPI(title="Gateway API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.published = published
    app.include_router(health_router({"valkey": valkey.ping_check(store), "secret_store": readiness_check(secrets)}))
    app.add_middleware(RequestIdMiddleware)
    return app
