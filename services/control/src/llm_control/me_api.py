"""My account: my profile and permissions, my name, language and time zone, my password and my devices."""

import asyncio
import re
import time
import zoneinfo
from collections.abc import Callable
from functools import cache
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, StringConstraints, field_validator, model_validator

from llm_control.access import SignedIn, signed_in
from llm_control.accounts import Accounts, WrongTry
from llm_control.auth_api import CodeBody, Name, Password, client_ip, too_many
from llm_control.mail_texts import languages
from llm_control.my_account import MyAccount
from llm_control.second_steps import CODE_WRONG, NO_SUCH_APP, PASSKEYS_LATER, SecondSteps
from llm_control.session_cookie import clear_cookies
from llm_control.sessions import NO_SUCH_SESSION, Sessions
from llm_control.settings import ControlSettings
from llm_control.throttle import Locked, Throttle
from llm_shared.errors import ApiError
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

CURRENT_WRONG = ApiError(400, "current_password_wrong", "The current password is wrong.", param="current_password")
LANGUAGE = re.compile(r"[a-z]{2}(-[A-Z]{2})?")


@cache
def time_zones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


class MeChange(BaseModel, extra="forbid"):
    """Only the fields that are sent change. An empty time zone or language means the organization's."""

    display_name: Name | None = None
    time_zone: Annotated[str, StringConstraints(max_length=64)] | None = None
    language: Annotated[str, StringConstraints(max_length=5)] | None = None
    release_notes_email: bool | None = None

    @field_validator("time_zone")
    @classmethod
    def known_time_zone(cls, value: str | None) -> str | None:
        if value is not None and value not in time_zones():
            raise ValueError("Choose a time zone from the list, such as Asia/Dubai.")
        return value

    @field_validator("language")
    @classmethod
    def known_language(cls, value: str | None) -> str | None:
        if value is not None and (not LANGUAGE.fullmatch(value) or value.split("-")[0] not in languages()):
            raise ValueError("Choose one of the languages the product offers.")
        return value

    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> MeChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in ("display_name", "release_notes_email"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class PasswordChange(BaseModel, extra="forbid"):
    current_password: Password
    new_password: Password


class NewSecondStep(BaseModel, extra="forbid"):
    kind: Literal["authenticator", "passkey"]
    label: Name


def _app_id(text: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise NO_SUCH_APP from None


def me_router(
    settings: ControlSettings,
    accounts: Accounts,
    sessions: Sessions,
    my: MyAccount,
    throttle: Throttle,
    second_steps: SecondSteps,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/me")
    key = settings.session_key
    me = Annotated[SignedIn, Depends(signed_in(key, sessions))]
    # Allowed to someone who must still add their second step, so they can add it, and see and end their sessions.
    setting_up = Annotated[SignedIn, Depends(signed_in(key, sessions, while_setting_up=True))]
    # Marked x-second-factor in the API file: a code within the last 10 minutes.
    confirmed = Annotated[SignedIn, Depends(signed_in(key, sessions, confirm=True))]
    setting_up_confirmed = Annotated[SignedIn, Depends(signed_in(key, sessions, while_setting_up=True, confirm=True))]

    async def counted(session: SignedIn, ip: str, check: Callable[[], bool]) -> None:
        """A code, counted and slowed down like a password. Raises CODE_WRONG when it is wrong."""
        start = time.monotonic()
        try:
            tries = await throttle.start_code(session.user_id, ip)
        except Locked as e:
            raise too_many(e) from None
        if not await asyncio.to_thread(check):
            wait = await throttle.wrong_code(session.user_id, ip, tries)
            await asyncio.sleep(max(0.0, start + wait - time.monotonic()))
            raise CODE_WRONG
        await throttle.right_code(session.user_id, ip)

    @router.get("", name="getMe")
    async def get_me(session: setting_up) -> dict[str, Any]:
        found = await asyncio.to_thread(my.show, session.user_id, session.session_id)
        return {**found, "has_second_step": session.has_second_step, "second_step_needed": session.second_step_needed}

    @router.patch("", name="changeMe")
    async def change_me(body: MeChange, request: Request, session: me) -> dict[str, Any]:
        changes = body.model_dump(include=body.model_fields_set)
        ip = client_ip(settings, request)
        return await asyncio.to_thread(my.change, session.user_id, session.session_id, ip, changes)

    @router.post("/password", status_code=204, name="changePassword")
    async def change_password(body: PasswordChange, request: Request, session: confirmed) -> Response:
        ip = client_ip(settings, request)
        email = await asyncio.to_thread(my.login_email, session.user_id, session.session_id)
        if email is None:
            raise ApiError(409, "no_password", "This account signs in with Microsoft, so it has no password here.")
        try:
            tries = await throttle.start_sign_in(email, ip)  # the same limits as signing in
        except Locked as e:
            raise too_many(e) from None
        start = time.monotonic()
        try:
            result = await asyncio.to_thread(
                accounts.change_password,
                session.user_id,
                session.session_id,
                body.current_password,
                body.new_password,
                ip,
            )
        except ApiError:  # the current password was right; only the new one, or a change in the meantime, failed
            await throttle.signed_in(email, ip)
            raise
        if isinstance(result, WrongTry):
            await asyncio.to_thread(accounts.record_wrong_current_password, session.user_id, session.session_id, ip)
            wait = await throttle.wrong_password(email, ip, tries)
            await asyncio.sleep(max(0.0, start + wait - time.monotonic()))  # slowed down like a wrong sign-in
            raise CURRENT_WRONG
        await throttle.signed_in(email, ip)
        return Response(status_code=204)

    @router.get("/sessions", name="listMySessions")
    async def list_my_sessions(
        session: setting_up, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(sessions.list_mine, session.user_id, session.session_id, limit, cursor)
        return found.body()

    @router.delete("/sessions/{session_id}", status_code=204, name="endMySession")
    async def end_my_session(session_id: str, request: Request, session: setting_up) -> Response:
        try:
            target = UUID(session_id)
        except ValueError:
            raise NO_SUCH_SESSION from None
        ip = client_ip(settings, request)
        await asyncio.to_thread(sessions.end_mine, session.user_id, session.session_id, target, ip)
        response = Response(status_code=204)
        if target == session.session_id:
            clear_cookies(response)
        return response

    @router.delete("/sessions", status_code=204, name="endAllMySessions")
    async def end_all_my_sessions(request: Request, session: setting_up) -> Response:
        ip = client_ip(settings, request)
        await asyncio.to_thread(sessions.end_all_mine, session.user_id, session.session_id, ip)
        response = Response(status_code=204)
        clear_cookies(response)
        return response

    @router.post("/confirm", status_code=204, name="confirmSecondFactor")
    async def confirm_second_factor(body: CodeBody, request: Request, session: me) -> Response:
        ip = client_ip(settings, request)
        await counted(session, ip, lambda: second_steps.confirm(session.user_id, session.session_id, body.code, ip))
        return Response(status_code=204)

    @router.get("/second-factors", name="listMySecondFactors")
    async def list_my_second_factors(
        session: setting_up, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(second_steps.list_mine, session.user_id, limit, cursor)
        return found.body()

    @router.post("/second-factors", status_code=201, name="addSecondFactor")
    async def add_second_factor(body: NewSecondStep, request: Request, session: setting_up_confirmed) -> dict[str, Any]:
        if body.kind == "passkey":
            raise PASSKEYS_LATER
        ip = client_ip(settings, request)
        new = await asyncio.to_thread(second_steps.add, session.user_id, session.session_id, body.label, ip)
        return {"id": new.id, "setup_address": new.setup_address, "recovery_codes": new.recovery_codes}

    @router.post("/second-factors/{factor_id}/confirm", status_code=204, name="confirmNewSecondFactor")
    async def confirm_new_second_factor(
        factor_id: str, body: CodeBody, request: Request, session: setting_up
    ) -> Response:
        app_id, ip = _app_id(factor_id), client_ip(settings, request)
        await counted(
            session, ip, lambda: second_steps.confirm_new(session.user_id, session.session_id, app_id, body.code, ip)
        )
        return Response(status_code=204)

    @router.delete("/second-factors/{factor_id}", status_code=204, name="removeSecondFactor")
    async def remove_second_factor(factor_id: str, request: Request, session: confirmed) -> Response:
        app_id, ip = _app_id(factor_id), client_ip(settings, request)
        await asyncio.to_thread(second_steps.remove, session.user_id, session.session_id, app_id, ip)
        return Response(status_code=204)

    return router
