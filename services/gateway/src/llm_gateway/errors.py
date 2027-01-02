"""The 22 errors of the Gateway, as `x-error-codes` in api/gateway.openapi.yaml lists them. A test compares the two.

Every error answers in the same shape, the one OpenAI libraries read. `x-should-retry` tells them whether to try
again: provider failures are already retried by the Gateway, so they say false, to avoid doing the work twice.
An error that asks the caller to wait says for how long in `Retry-After`. A message never holds a prompt, a secret
or an internal address: a crash answers with the plain gateway_error message. The log keeps where it
happened, but not its words.
"""

import logging
import traceback
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from llm_shared.logs import request_id

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Known:
    status: int
    type: str
    retry: bool
    recorded_as: str | None  # the error type saved with the request; None: the request is not saved
    message: str
    waits: bool = False  # answers with Retry-After, which must then be given


_I, _A, _P, _R, _V = (
    "invalid_request_error",
    "authentication_error",
    "permission_error",
    "rate_limit_error",
    "provider_error",
)
_BAD = "invalid_request"
ERRORS: dict[str, Known] = {
    "invalid_request": Known(400, _I, False, _BAD, "The request is not valid."),
    "unsupported_field": Known(400, _I, False, _BAD, "A field is unknown or not allowed."),
    "model_mismatch": Known(
        400, _I, False, _BAD, "The model cannot do what was asked, and the project does not allow changes."
    ),
    "context_too_long": Known(400, _I, False, _BAD, "The input is longer than the model accepts."),
    "tag_required": Known(400, _I, False, _BAD, "A required tag is missing in production."),
    "invalid_key": Known(401, _A, False, None, "The key or token is wrong, expired or revoked."),
    "wrong_region": Known(401, _A, False, None, "The key belongs to another region."),
    "budget_reached": Known(402, "budget_error", False, "budget_reached", "The budget for this period is used up."),
    "model_not_allowed": Known(403, _P, False, _BAD, "The project or key may not use this model."),
    "address_not_allowed": Known(
        403, _P, False, "sign_in_failed", "The call came from an IP address outside the key's list."
    ),
    "emergency_stop": Known(
        403, _P, False, "emergency_stop", "An administrator has stopped this model, key, user, project or provider."
    ),
    "model_not_found": Known(404, _I, False, _BAD, "There is no model or route with this name."),
    "model_retired": Known(
        404, _I, False, "model_retired", "The provider has withdrawn the model and no fallback worked."
    ),
    "request_in_progress": Known(
        409, _I, True, None, "The first call with this idempotency key is still running.", waits=True
    ),
    "request_too_large": Known(413, _I, False, _BAD, "The body is larger than the limit."),
    "idempotency_mismatch": Known(422, _I, False, None, "The same idempotency key was used with a different body."),
    "limit_reached": Known(
        429, _R, True, "limit_reached", "A gateway limit is reached. Wait for Retry-After.", waits=True
    ),
    "provider_busy": Known(
        429,
        _R,
        True,
        "rate_limited",
        "Every allowed provider account is at its limit. Wait for Retry-After.",
        waits=True,
    ),
    "gateway_error": Known(500, "gateway_error", True, "gateway_error", "The gateway failed."),
    "provider_error": Known(502, _V, False, "provider_error", "The provider failed after all retries."),
    "no_healthy_route": Known(503, _V, False, "provider_outage", "No allowed provider is healthy."),
    "timeout": Known(504, _V, False, "timeout", "The model did not answer in time."),
}
# An address or method the Gateway does not have. Not one of the 22, as no call reached the Gateway's steps.
NO_SUCH_OPERATION = "There is no such operation. See the API guide for the addresses and methods."


class GatewayError(Exception):
    """Ends a call with one of the 22 errors. `message` replaces the standard one, in plain words; `param`
    names the field at fault."""

    def __init__(
        self, code: str, *, message: str | None = None, param: str | None = None, retry_after: int | None = None
    ) -> None:
        self.known = ERRORS[code]
        if self.known.waits != (retry_after is not None) or (retry_after is not None and retry_after < 1):
            raise ValueError(f"{code} needs a wait of a whole second or more if, and only if, it asks for one.")
        super().__init__(code)
        self.code, self.message, self.param, self.retry_after = code, message or self.known.message, param, retry_after


def answer(error: GatewayError, request: Request | None = None, status: int | None = None) -> JSONResponse:
    # A crash is answered outside the middleware that sets the ID, which then keeps it on the request.
    inside = request_id.get()
    rid = inside or (request.scope.get("state", {}).get("request_id", "") if request else "")
    headers = {"x-should-retry": "true" if error.known.retry else "false"}
    if not inside and rid:
        headers["x-request-id"] = rid  # the middleware did not see this answer, so it cannot add the ID
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(body_of(error, rid), status_code=status or error.known.status, headers=headers)


def body_of(error: GatewayError, rid: str) -> dict[str, Any]:
    """The error as OpenAI's libraries read it: as an answer, or as the last part of a stream that broke off."""
    return {
        "error": {
            "message": error.message,
            "type": error.known.type,
            "param": error.param,
            "code": error.code,
            "gateway": {"request_id": rid, "should_retry": error.known.retry},
        }
    }


def log_crash(what: str, error: BaseException) -> None:
    """Logs what failed and where, but not the words of the error: they can hold a prompt or an answer."""
    where = [f"{f.filename}:{f.lineno} in {f.name}" for f in traceback.extract_tb(error.__traceback__)]
    log.error(what, extra={"error_type": type(error).__name__, "where": where})


def install_errors(app: FastAPI) -> None:
    @app.exception_handler(GatewayError)
    async def known(request: Request, error: GatewayError) -> JSONResponse:
        return answer(error, request)

    @app.exception_handler(StarletteHTTPException)
    async def no_such_operation(request: Request, error: StarletteHTTPException) -> JSONResponse:
        return answer(GatewayError("invalid_request", message=NO_SUCH_OPERATION), request, error.status_code)

    @app.exception_handler(Exception)
    async def crashed(request: Request, error: Exception) -> JSONResponse:
        log_crash("The gateway failed", error)
        return answer(GatewayError("gateway_error"), request)
