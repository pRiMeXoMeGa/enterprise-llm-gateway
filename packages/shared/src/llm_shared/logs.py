"""Structured logs: one JSON object per line, with the request ID, and nothing secret.

The filter works in two ways. Fields whose name says they hold a prompt, a reply or a secret are replaced
whole. Every text, including the message and error traces, is searched for keys, tokens and passwords.
Prompts in free text cannot be recognised, so code must never put them in a message: pass them as a field.
"""

import json
import logging
import re
import sys
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, TextIO

REMOVED = "[removed]"
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Field names that hold a prompt, a reply or a secret. Compared in lower case.
_SECRET_NAMES = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "password",
        "secret",
        "token",
        "api_key",
        "apikey",
        "key",
        "prompt",
        "prompts",
        "messages",
        "message_content",
        "content",
        "input",
        "instructions",
        "reply",
        "completion",
        "output_text",
        "body",
        "headers_raw",
    }
)
_SECRET_ENDINGS = ("_password", "_secret", "_token", "_key", "_prompt", "_content")
_PATTERNS = [
    (re.compile(r"\bgw_[A-Za-z0-9_-]{8,}"), REMOVED),  # our own API keys
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), REMOVED),  # OpenAI and Anthropic keys
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REMOVED),  # Amazon access keys
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+"), REMOVED),  # signed tokens
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+"), r"\1 " + REMOVED),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*[^\s,;&]+"), r"\1=" + REMOVED),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^:/\s@]+):[^@\s]+@"), r"\1:" + REMOVED + "@"),  # passwords in addresses
    # Sign-in codes and states in addresses, such as Microsoft's return: ?code=...&state=...
    (re.compile(r"([?&](?:code|state|session_state|id_token|token)=)[^&\s\"']+"), r"\1" + REMOVED),
]
_STANDARD = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}


def clean_text(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _is_secret_name(name: str) -> bool:
    lower = name.lower()
    return lower in _SECRET_NAMES or lower.endswith(_SECRET_ENDINGS)


def clean(value: Any, name: str = "") -> Any:
    if name and _is_secret_name(name):
        return REMOVED
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {k: clean(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [clean(v) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return clean_text(str(value))


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "message": clean_text(record.getMessage()),
        }
        if rid := request_id.get():
            line["request_id"] = rid
        for name, value in vars(record).items():
            if name not in _STANDARD and not name.startswith("_"):
                line[name] = clean(value, name)
        if record.exc_info:
            line["error"] = clean_text(self.formatException(record.exc_info))
        return json.dumps(line, ensure_ascii=False, default=str)


def configure(service: str, level: str, stream: TextIO = sys.stdout) -> None:
    """Sends every log line, including those of uvicorn, through the JSON formatter."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
        logging.getLogger(name).setLevel(logging.NOTSET)  # follows the level above, whatever uvicorn set before


type Scope = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
type Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
type App = Callable[[Scope, Receive, Send], Awaitable[None]]


def _valid_request_id(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


class RequestIdMiddleware:
    """Gives every request an ID, keeps a valid one from the caller, and returns it in x-request-id."""

    def __init__(self, app: App) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = given.lower() if _valid_request_id(given) else str(uuid.uuid7())
        scope.setdefault("state", {})["request_id"] = rid  # for errors answered outside this middleware

        async def send_with_id(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", rid.encode())]
            await send(message)

        token = request_id.set(rid)
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id.reset(token)
