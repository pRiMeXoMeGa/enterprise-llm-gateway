"""Who is signed in: the access cookie, and a check in the database that its session is still open.

The check runs on every signed-in request, so a session ended on another device is refused at once, not only
when its 10 minutes of access run out. It also applies the second step:

- Someone who must have a second step but has none yet may only set it up, see their profile and devices, and
  sign out (while_setting_up=True). Everything else answers 403 second_step_setup_needed.
- Operations marked x-second-factor in the API file (confirm=True) ask for a code again when the last one in this
  session is more than 10 minutes old: 403 confirm_it_is_you. Someone without a second step has nothing to
  confirm with, and is let through.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Request
from pydantic import SecretStr

from llm_control.session_cookie import COOKIE, read
from llm_control.sessions import NOT_SIGNED_IN, Sessions
from llm_shared.errors import ApiError

CONFIRM_EVERY = timedelta(minutes=10)
SET_UP_FIRST = ApiError(
    403, "second_step_setup_needed", "Your account needs a second step. Add an authenticator app first."
)
CONFIRM_FIRST = ApiError(
    403, "confirm_it_is_you", "Enter a code from your authenticator app to confirm it is you, then try again."
)


@dataclass(frozen=True)
class SignedIn:
    session_id: UUID
    user_id: UUID
    has_second_step: bool
    second_step_needed: bool = False  # the account must add an app before anything else


@dataclass(frozen=True)
class SignInCheck:
    """The dependency of every signed-in route. Its settings can be read, so a test compares them with the API file."""

    key: SecretStr
    sessions: Sessions
    while_setting_up: bool = False
    confirm: bool = False

    async def __call__(self, request: Request) -> SignedIn:
        found = read(self.key, request.cookies.get(COOKIE))
        if found is None:
            raise NOT_SIGNED_IN
        state = await asyncio.to_thread(self.sessions.state, found.session_id, found.user_id)
        if state is None:
            raise NOT_SIGNED_IN
        if state.needs_second_step and not state.has_second_step and not self.while_setting_up:
            raise SET_UP_FIRST
        if self.confirm and state.has_second_step:
            checked = state.second_step_at
            if checked is None or checked < datetime.now(UTC) - CONFIRM_EVERY:
                raise CONFIRM_FIRST
        needed = state.needs_second_step and not state.has_second_step
        return SignedIn(found.session_id, found.user_id, state.has_second_step, needed)


def signed_in(
    key: SecretStr, sessions: Sessions, *, while_setting_up: bool = False, confirm: bool = False
) -> SignInCheck:
    return SignInCheck(key, sessions, while_setting_up, confirm)
