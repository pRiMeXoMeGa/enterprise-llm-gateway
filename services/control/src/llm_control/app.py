"""The Control application: the API behind the admin website."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from llm_control.accounts import Accounts
from llm_control.auth_api import auth_router
from llm_control.database import Database, readiness
from llm_control.mail import Mailer
from llm_control.passwords import leaked, stand_in_hash
from llm_control.settings import ControlSettings
from llm_control.throttle import Throttle
from llm_shared import valkey
from llm_shared.errors import install_error_handlers
from llm_shared.health import health_router
from llm_shared.logs import RequestIdMiddleware
from llm_shared.secret_store import open_store, readiness_check


def create_app(settings: ControlSettings) -> FastAPI:
    store = valkey.connect(settings)
    secrets = open_store(settings, writable=True)
    db = Database(settings)
    sign_in_db = Database(settings.login("app_sign_in", settings.sign_in_database_password))
    accounts = Accounts(sign_in_db, settings.leaked_passwords_file)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Ready before the first sign-in, so the first answer is not slower than the others.
        await asyncio.to_thread(stand_in_hash)
        await asyncio.to_thread(leaked, settings.leaked_passwords_file)
        yield
        await store.aclose()
        db.close()
        sign_in_db.close()

    app = FastAPI(title="Control API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router({**readiness(db, store), "secret_store": readiness_check(secrets)}))

    app.include_router(auth_router(settings, accounts, Throttle(store, settings), Mailer(settings)))

    @app.get("/api/v1/stand-ins", name="listStandIns")
    async def list_stand_ins() -> dict[str, list[str]]:
        # Open to everyone until sign-in exists. Step 1.12 limits it to administrators.
        return {"stand_ins": settings.stand_ins()}

    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    return app
