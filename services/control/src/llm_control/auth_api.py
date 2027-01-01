"""Sign-up, email confirmation, sign-in, renewal, sign-out and password reset, as the API file describes them.

What the outside sees never shows whether an address has an account:
- sign-up and "forgot password" always answer 202, and the mail goes out after the answer;
- a wrong password and an unknown address get the same answer;
- these answers never come sooner than PUBLIC_ANSWER_SECONDS, and an unknown address still runs a full password check.
"""

import asyncio
import logging
import time
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, StringConstraints

from llm_control.access import SignedIn, signed_in
from llm_control.accounts import (
    CHOOSE_PASSWORD_LINK,
    RESET_PASSWORD_LINK,
    SECOND_STEP_EXPIRED,
    Accounts,
    Outgoing,
    SecondStepNeeded,
    WrongTry,
)
from llm_control.devices import device_name
from llm_control.invitations import INVITATION_LASTS
from llm_control.mail import Mailer
from llm_control.mail_texts import mail
from llm_control.pending_sign_in import WAITS_SECONDS, PendingSignIns
from llm_control.second_steps import CODE_WRONG
from llm_control.session_cookie import (
    RENEWAL_COOKIE,
    SECOND_STEP_COOKIE,
    clear_cookies,
    clear_second_step_cookie,
    set_cookies,
    set_second_step_cookie,
)
from llm_control.sessions import NOT_SIGNED_IN, Ended, Opened, Sessions
from llm_control.settings import ControlSettings
from llm_control.throttle import Locked, Throttle
from llm_shared.errors import ApiError, api_error_response

log = logging.getLogger(__name__)

Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s.]+$"),
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Password = Annotated[str, StringConstraints(min_length=1, max_length=1000)]  # the rules come later, in plain words
Token = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class SignUpBody(BaseModel, extra="forbid"):
    email: Email
    password: Password
    display_name: Name
    invitation_token: Token | None = None  # from an invitation's link: confirming the address accepts it


class TokenBody(BaseModel, extra="forbid"):
    token: Token


class SignInBody(BaseModel, extra="forbid"):
    email: Email
    password: Password


class EmailBody(BaseModel, extra="forbid"):
    email: Email


class ResetBody(BaseModel, extra="forbid"):
    token: Token
    password: Password


Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class CodeBody(BaseModel, extra="forbid"):
    code: Code


class SignInReply(BaseModel):
    status: str


WRONG = ApiError(401, "sign_in_failed", "The email address or the password is wrong.")


def too_many(locked: Locked) -> ApiError:
    minutes = max(1, -(-locked.seconds // 60))
    return ApiError(
        429,
        "too_many_tries",
        f"Too many tries. Wait {minutes} minute{'s' if minutes > 1 else ''} and try again.",
        headers={"Retry-After": str(locked.seconds)},
    )


def client_ip(settings: ControlSettings, request: Request) -> str:
    if settings.trust_proxy and (forwarded := request.headers.get("x-real-ip")):
        return forwarded.strip()
    return request.client.host if request.client else ""


class MailSender:
    """Sends the mails of sign-in and setup, with their links, in the person's language or the region's."""

    def __init__(self, settings: ControlSettings, mailer: Mailer) -> None:
        self._base = str(settings.public_url).rstrip("/")
        self._language = settings.region_settings().language
        self._mailer = mailer

    async def send(self, outgoing: Outgoing) -> None:
        base = self._base
        links = {
            "verify_email": f"{base}/verify-email#token={outgoing.token}",
            "reset_password": f"{base}/reset-password#token={outgoing.token}",
            "choose_password": f"{base}/choose-password#token={outgoing.token}",
            "already_registered": f"{base}/reset-password",
            "invitation": f"{base}/invitation#token={outgoing.token}",
            "model_retired": f"{base}/models",
        }
        words = {
            "minutes": str(int(RESET_PASSWORD_LINK.total_seconds() // 60)),
            "days": str(INVITATION_LASTS.days if outgoing.kind == "invitation" else CHOOSE_PASSWORD_LINK.days),
            **outgoing.details,
        }
        if outgoing.kind in links:
            words["link"] = links[outgoing.kind]
        try:
            await self._mailer.send(mail(outgoing.kind, outgoing.language or self._language, outgoing.to, **words))
        except Exception as e:
            # Only the kind of error: the address is personal and the message could hold the server's name.
            log.warning("A mail could not be sent", extra={"mail": outgoing.kind, "error_kind": type(e).__name__})


def auth_router(
    settings: ControlSettings,
    accounts: Accounts,
    sessions: Sessions,
    throttle: Throttle,
    mails: MailSender,
    pending: PendingSignIns,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth")
    send = mails.send

    session = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions, while_setting_up=True))]

    async def wait_until(start: float, extra: float = 0.0) -> None:
        await asyncio.sleep(max(0.0, settings.public_answer_seconds + extra - (time.monotonic() - start)))

    async def send_later(background: BackgroundTasks, outgoing: Outgoing | None) -> None:
        if outgoing is not None and await throttle.may_mail(outgoing.to):
            background.add_task(send, outgoing)

    async def signed_in_now(
        response: Response, background: BackgroundTasks, opened: Opened, device: str | None, ip: str
    ) -> None:
        set_cookies(
            response,
            settings.session_key,
            opened.session_id,
            opened.user_id,
            opened.renewal_token,
            opened.renewal_expires_at,
        )
        # Every sign-in of an emergency account alerts every platform owner. Alerts are never held back.
        for alert in await asyncio.to_thread(accounts.emergency_alerts, opened.user_id, device, ip):
            background.add_task(send, alert)

    @router.post("/sign-up", status_code=202, name="signUp")
    async def sign_up(body: SignUpBody, request: Request, background: BackgroundTasks) -> Response:
        start, ip = time.monotonic(), client_ip(settings, request)
        try:
            try:
                await throttle.check_request(ip)
            except Locked as e:
                raise too_many(e) from None
            outgoing = await asyncio.to_thread(
                accounts.sign_up, body.email, body.password, body.display_name, ip, body.invitation_token
            )
            await send_later(background, outgoing)
            return Response(status_code=202)
        finally:
            await wait_until(start)

    @router.post("/verify-email", status_code=204, name="verifyEmail")
    async def verify_email(body: TokenBody, request: Request) -> Response:
        await asyncio.to_thread(accounts.verify_email, body.token, client_ip(settings, request))
        return Response(status_code=204)

    @router.post("/sign-in", name="signIn")
    async def sign_in(
        body: SignInBody, request: Request, response: Response, background: BackgroundTasks
    ) -> SignInReply:
        start, ip = time.monotonic(), client_ip(settings, request)
        device = device_name(request.headers.get("user-agent"))
        try:
            try:
                tries = await throttle.start_sign_in(body.email, ip)
            except Locked as e:
                raise too_many(e) from None
            done = await asyncio.to_thread(accounts.sign_in, body.email, body.password, ip, device)
            if isinstance(done, WrongTry):
                await asyncio.to_thread(accounts.record_wrong_try, done, ip)
                extra = await throttle.wrong_password(body.email, ip, tries)
                await wait_until(start, extra)
                raise WRONG
            await throttle.signed_in(body.email, ip)
            if isinstance(done, SecondStepNeeded):
                waiting = await pending.start(done.user_id, done.password_set_at, device)
                set_second_step_cookie(response, waiting, WAITS_SECONDS)
                return SignInReply(status="second_factor_needed")
            await signed_in_now(response, background, done, device, ip)
            return SignInReply(status="signed_in")
        finally:
            await wait_until(start)

    @router.post("/second-factor", status_code=204, name="finishSecondFactor")
    async def finish_second_factor(body: CodeBody, request: Request, background: BackgroundTasks) -> Response:
        start, ip = time.monotonic(), client_ip(settings, request)
        token = request.cookies.get(SECOND_STEP_COOKIE)
        waiting = await pending.take(token)  # taken out while the code is checked: one request finishes it at most
        if token is None or waiting is None:
            raise SECOND_STEP_EXPIRED
        try:
            tries = await throttle.start_code(waiting.user_id, ip)
        except Locked as e:
            await pending.give_back(token, waiting)
            raise too_many(e) from None
        opened = await asyncio.to_thread(
            accounts.finish_sign_in,
            waiting.user_id,
            waiting.password_set_at,
            body.code,
            ip,
            waiting.device,
            waiting.method,
        )
        if opened is None:
            await pending.give_back(token, waiting)
            wait = await throttle.wrong_code(waiting.user_id, ip, tries)
            await asyncio.sleep(max(0.0, start + wait - time.monotonic()))
            raise CODE_WRONG
        await throttle.right_code(waiting.user_id, ip)
        response = Response(status_code=204)
        clear_second_step_cookie(response)
        await signed_in_now(response, background, opened, waiting.device, ip)
        return response

    @router.post("/refresh", status_code=204, name="refreshSession")
    async def refresh_session(request: Request) -> Response:
        token = request.cookies.get(RENEWAL_COOKIE)
        if not token or len(token) > 200:
            raise NOT_SIGNED_IN
        renewed = await asyncio.to_thread(sessions.renew, token, client_ip(settings, request))
        if isinstance(renewed, Ended):
            ended = api_error_response(NOT_SIGNED_IN)
            clear_cookies(ended)
            return ended
        response = Response(status_code=204)
        set_cookies(
            response,
            settings.session_key,
            renewed.session_id,
            renewed.user_id,
            renewed.renewal_token,
            renewed.renewal_expires_at,
        )
        return response

    @router.post("/sign-out", status_code=204, name="signOut")
    async def sign_out(request: Request, me: session) -> Response:
        await asyncio.to_thread(accounts.sign_out, me.session_id, me.user_id, client_ip(settings, request))
        response = Response(status_code=204)
        clear_cookies(response)
        return response

    @router.post("/password/forgot", status_code=202, name="forgotPassword")
    async def forgot_password(body: EmailBody, request: Request, background: BackgroundTasks) -> Response:
        start, ip = time.monotonic(), client_ip(settings, request)
        try:
            try:
                await throttle.check_request(ip)
            except Locked as e:
                raise too_many(e) from None
            await send_later(background, await asyncio.to_thread(accounts.forgot_password, body.email, ip))
            return Response(status_code=202)
        finally:
            await wait_until(start)

    @router.post("/password/reset", status_code=204, name="resetPassword")
    async def reset_password(body: ResetBody, request: Request) -> Response:
        email = await asyncio.to_thread(
            accounts.reset_password, body.token, body.password, client_ip(settings, request)
        )
        await throttle.password_reset(email)
        return Response(status_code=204)

    return router
