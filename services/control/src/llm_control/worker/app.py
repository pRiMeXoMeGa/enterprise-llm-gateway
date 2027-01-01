"""The Worker: background work inside Control, with its own login. It saves usage records from step 1.23 on.

For now it copies the newest fingerprint of every audit log to a separate place, at start and then every hour,
writes down which settings each Gateway copy uses, and reports whether it is alive and whether it can reach the
database and Valkey.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from llm_control.audit_log import FingerprintFolder, copy_newest_fingerprints
from llm_control.database import Database, readiness
from llm_control.settings import WorkerSettings
from llm_control.worker.instances import COPY_EVERY, InstanceReports
from llm_shared import valkey
from llm_shared.health import health_router

log = logging.getLogger(__name__)


async def copy_every(seconds: int, db: Database, folder: FingerprintFolder) -> None:
    """Copies the newest fingerprints now and then every few seconds. A failed copy is logged and tried again."""
    while True:
        try:
            await asyncio.to_thread(copy_newest_fingerprints, db, folder)
        except Exception:
            log.exception("Could not copy the newest fingerprints of the audit logs; trying again later")
        await asyncio.sleep(seconds)


async def copy_reports_every(seconds: float, reports: InstanceReports, store: Redis) -> None:
    """Which settings each Gateway copy uses, every few seconds. Valkey or the database may be away for a while."""
    while True:
        try:
            await reports.copy(store)
        except Exception:
            log.exception("Could not write down which settings the Gateway copies use; trying again soon")
        await asyncio.sleep(seconds)


def create_worker_app(settings: WorkerSettings) -> FastAPI:
    store = valkey.connect(settings)
    db = Database(settings)
    folder = FingerprintFolder(settings.audit_fingerprint_folder)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        copying = asyncio.create_task(copy_every(settings.audit_copy_seconds, db, folder))
        reporting = asyncio.create_task(copy_reports_every(COPY_EVERY, InstanceReports(db), store))
        yield
        for task in (copying, reporting):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await store.aclose()
        db.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(health_router(readiness(db, store)))
    return app
