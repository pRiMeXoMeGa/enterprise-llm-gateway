"""The common error shape of the Control API, and the handlers that give every error that shape.

{"error": {"message", "type", "param", "code", "request_id", "fields"}}. The message is plain words and never
holds a prompt, a secret or an internal address. An unexpected failure says only that something went wrong.
"""

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from llm_shared.logs import request_id

log = logging.getLogger(__name__)

_TYPES = {401: "authentication_error", 403: "permission_error", 429: "rate_limit_error"}
_HTTP_CODES = {404: "not_found", 405: "method_not_allowed", 406: "not_acceptable", 415: "unsupported_media_type"}
_HTTP_MESSAGES = {
    404: "There is nothing at this address.",
    405: "This address does not accept this method.",
    406: "This address cannot answer in the format asked for.",
    415: "The request body has a format this address does not accept.",
}


def error_type(status: int) -> str:
    return _TYPES.get(status, "server_error" if status >= 500 else "invalid_request_error")


class ApiError(Exception):
    """An error the caller can understand and act on."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        param: str | None = None,
        fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.param, self.fields, self.headers = param, fields, headers


def error_body(
    status: int,
    code: str,
    message: str,
    rid: str | None,
    param: str | None = None,
    fields: dict[str, str] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"message": message, "type": error_type(status), "param": param, "code": code}
    if rid:
        error["request_id"] = rid
    if fields:
        error["fields"] = fields
    return {"error": error}


def _rid(request: Request) -> str | None:
    # The request ID middleware leaves it in the request state too, for errors caught outside it.
    return request_id.get() or getattr(request.state, "request_id", None)


def _reply(status: int, body: dict[str, Any], headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=dict(headers) if headers else None)


def api_error_response(exc: ApiError) -> JSONResponse:
    """The answer for an ApiError outside a route, such as in a middleware inside the request ID middleware."""
    return _reply(
        exc.status, error_body(exc.status, exc.code, exc.message, request_id.get(), exc.param, exc.fields), exc.headers
    )


def _field_name(location: tuple[Any, ...]) -> str:
    parts = [str(p) for p in location if p not in ("body", "query", "path", "header", "cookie")]
    return ".".join(parts) or "body"


def install_error_handlers(app: FastAPI) -> None:
    async def api_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ApiError)
        body = error_body(exc.status, exc.code, exc.message, _rid(request), exc.param, exc.fields)
        return _reply(exc.status, body, exc.headers)

    async def wrong_input(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        # Only the place and the kind of problem: never the value that was sent, which could be a secret.
        fields = {_field_name(tuple(e["loc"])): str(e["msg"]) for e in exc.errors()}
        body = error_body(422, "invalid_request", "Some values need fixing.", _rid(request), None, fields)
        return _reply(422, body)

    async def http_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, HTTPException)
        code = _HTTP_CODES.get(exc.status_code, "request_failed")
        message = _HTTP_MESSAGES.get(exc.status_code, "The request cannot be answered.")
        return _reply(exc.status_code, error_body(exc.status_code, code, message, _rid(request)), exc.headers)

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("Unexpected failure", exc_info=exc)
        message = "Something went wrong on our side. Try again in a moment."
        rid = _rid(request)
        # This reply leaves outside the request ID middleware, so it adds the ID itself.
        return _reply(500, error_body(500, "internal_error", message, rid), {"x-request-id": rid} if rid else None)

    app.add_exception_handler(ApiError, api_error)
    app.add_exception_handler(RequestValidationError, wrong_input)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(Exception, unexpected)
