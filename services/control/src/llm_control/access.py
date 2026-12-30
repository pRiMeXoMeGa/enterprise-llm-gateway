"""Who is signed in: the access cookie, and a check in the database that its session is still open.

The check runs on every signed-in request, so a session ended on another device is refused at once, not only
when its 10 minutes of access run out.
"""

import asyncio
from collections.abc import Awaitable, Callable

from fastapi import Request
from pydantic import SecretStr

from llm_control.session_cookie import COOKIE, SessionToken, read
from llm_control.sessions import NOT_SIGNED_IN, Sessions


def signed_in(key: SecretStr, sessions: Sessions) -> Callable[[Request], Awaitable[SessionToken]]:
    async def dependency(request: Request) -> SessionToken:
        found = read(key, request.cookies.get(COOKIE))
        if found is None or not await asyncio.to_thread(sessions.is_open, found.session_id, found.user_id):
            raise NOT_SIGNED_IN
        return found

    return dependency
