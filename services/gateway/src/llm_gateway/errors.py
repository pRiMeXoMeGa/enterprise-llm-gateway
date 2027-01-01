"""The 22 errors of the Gateway, as `x-error-codes` in api/gateway.openapi.yaml lists them. A test compares the two.

Every error answers in the same shape, the one OpenAI libraries read. `x-should-retry` tells them whether to try
again: provider failures are already retried by the Gateway, so they say false, to avoid doing the work twice.
An error that asks the caller to wait says for how long in `Retry-After`. A message never holds a prompt, a secret
or an internal address: a crash answers with the plain gateway_error message, and its details go only to the log.
"""

import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from llm_shared.logs import request_id

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Known:
    status: int
    type: str
    retry: bool
    message: str
    waits: bool = False  # answers with Retry-After


_I, _A, _P = "invalid_request_error", "authentication_error", "permission_error"
ERRORS: dict[str, Known] = {
    "invalid_request": Known(400, _I, False, "The request is not valid."),
    "unsupported_field": Known(400, _I, False, "A field is unknown or not allowed."),
    "model_mismatch": Known(
        400, _I, False, "The model cannot do what was asked, and the project does not allow changes."
    ),
    "context_too_long": Known(400, _I, False, "The input is longer than the model accepts."),
    "tag_required": Known(400, _I, False, "A required tag is missing in production."),
    "invalid_key": Known(401, _A, False, "The key or token is wrong, expired or revoked."),
    "wrong_region": Known(401, _A, False, "The key belongs to another region."),
    "budget_reached": Known(402, "budget_error", False, "The budget for this period is used up."),
    "model_not_allowed": Known(403, _P, False, "The project or key may not use this model."),
    "address_not_allowed": Known(403, _P, False, "The call came from an IP address outside the key's list."),
    "emergency_stop": Known(403, _P, False, "An administrator has stopped this model, key, user, project or provider."),
    "model_not_found": Known(404, _I, False, "There is no model or route with this name."),
    "model_retired": Known(404, _I, False, "The provider has withdrawn the model and no fallback worked."),
    "request_in_progress": Known(
        409, _I, True, "The first call with this idempotency key is still running.", waits=True
    ),
    "request_too_large": Known(413, _I, False, "The body is larger than the limit."),
    "idempotency_mismatch": Known(422, _I, False, "The same idempotency key was used with a different body."),
    "limit_reached": Known(429, "rate_limit_error", True, "A gateway limit is reached. Wait for Retry-After.", True),
    "provider_busy": Known(
        429, "rate_limit_error", True, "Every allowed provider account is at its limit. Wait for Retry-After.", True
    ),
    "gateway_error": Known(500, "gateway_error", True, "The gateway failed."),
    "provider_error": Known(502, "provider_error", False, "The provider failed after all retries."),
    "no_healthy_route": Known(503, "provider_error", False, "No allowed provider is healthy."),
    "timeout": Known(504, "provider_error", False, "The model did not answer in time."),
}


class GatewayError(Exception):
    """Ends a call with one of the 22 errors. `message` replaces the standard one, in plain words; `param`
    names the field at fault."""

    def __init__(
        self, code: str, *, message: str | None = None, param: str | None = None, retry_after: int | None = None
    ) -> None:
        self.known = ERRORS[code]
        if retry_after is not None and (not self.known.waits or retry_after < 1):
            raise ValueError(f"{code} does not ask the caller to wait, or the wait is not a whole second or more.")
        super().__init__(code)
        self.code, self.message, self.param, self.retry_after = code, message or self.known.message, param, retry_after


def answer(error: GatewayError, request: Request | None = None) -> JSONResponse:
    # A crash is answered outside the middleware that sets the ID, which then keeps it on the request.
    inside = request_id.get()
    rid = inside or (request.scope.get("state", {}).get("request_id", "") if request else "")
    headers = {"x-should-retry": "true" if error.known.retry else "false"}
    if not inside and rid:
        headers["x-request-id"] = rid  # the middleware did not see this answer, so it cannot add the ID
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    body = {
        "error": {
            "message": error.message,
            "type": error.known.type,
            "param": error.param,
            "code": error.code,
            "gateway": {"request_id": rid, "should_retry": error.known.retry},
        }
    }
    return JSONResponse(body, status_code=error.known.status, headers=headers)


def install_errors(app: FastAPI) -> None:
    @app.exception_handler(GatewayError)
    async def known(request: Request, error: GatewayError) -> JSONResponse:
        return answer(error, request)

    @app.exception_handler(Exception)
    async def crashed(request: Request, error: Exception) -> JSONResponse:
        log.exception("The gateway failed", exc_info=error)
        return answer(GatewayError("gateway_error"), request)
