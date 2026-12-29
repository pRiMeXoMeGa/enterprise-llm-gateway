"""Two addresses for every service: /health/live (the process runs) and /health/ready (it can do its work)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

from fastapi import APIRouter
from fastapi.responses import JSONResponse

type Check = Callable[[], Awaitable[None]]
TIMEOUT_SECONDS = 2.0
log = logging.getLogger(__name__)


async def _run(name: str, check: Check) -> str:
    try:
        await asyncio.wait_for(check(), TIMEOUT_SECONDS)
    except Exception as e:
        # Only the kind of error is logged: details can hold addresses or names.
        log.warning("Readiness check failed", extra={"check": name, "error_kind": type(e).__name__})
        return "failed"
    return "ok"


def health_router(checks: Mapping[str, Check]) -> APIRouter:
    router = APIRouter(prefix="/health", include_in_schema=False)

    @router.get("/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @router.get("/ready")
    async def ready() -> JSONResponse:
        results = dict(zip(checks, await asyncio.gather(*(_run(n, c) for n, c in checks.items())), strict=True))
        ok = all(r == "ok" for r in results.values())
        return JSONResponse(
            {"status": "ready" if ok else "not_ready", "checks": results}, status_code=200 if ok else 503
        )

    return router
