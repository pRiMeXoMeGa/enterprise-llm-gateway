"""Changes are accepted only from the website's own address.

A browser sends an Origin header with every POST, PUT, PATCH and DELETE. A page on another website can make the
browser send a change with the person's cookies, but it cannot fake this header. So a change whose Origin is not
the website's own address, or that has none, is refused before it reaches any route. This covers sign-up and
sign-in too, so nobody can be signed in to someone else's account without noticing.

Hand-written tools such as curl must send the header themselves: -H "Origin: <the website's address>".
"""

from urllib.parse import urlsplit

from pydantic import AnyHttpUrl
from starlette.types import ASGIApp, Receive, Scope, Send

from llm_shared.errors import ApiError, api_error_response

CHANGES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
WRONG_ORIGIN = ApiError(403, "wrong_origin", "Changes are accepted only from this website's own address.")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname or parts.path not in ("", "/"):
        return None
    return parts.scheme, parts.hostname.lower(), port or _DEFAULT_PORTS[parts.scheme]


class SameOriginOnly:
    def __init__(self, app: ASGIApp, website: AnyHttpUrl) -> None:
        self.app = app
        self.website = _origin(str(website))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in CHANGES:
            sent = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"origin"), None)
            if sent is None or _origin(sent) != self.website:
                response = api_error_response(WRONG_ORIGIN)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
