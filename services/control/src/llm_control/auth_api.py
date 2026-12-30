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

from llm_control.access import signed_in
from llm_control.accounts import RESET_PASSWORD_LINK, Accounts, Outgoing, WrongTry
from llm_control.devices import device_name
from llm_control.mail import Mailer
from llm_control.mail_texts import mail
from llm_control.session_cookie import RENEWAL_COOKIE, SessionToken, clear_cookies, set_cookies
from llm_control.sessions import NOT_SIGNED_IN, Ended, Sessions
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
    invitation_token: Token | None = None  # used from step 1.09 on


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


def auth_router(
    settings: ControlSettings, accounts: Accounts, sessions: Sessions, throttle: Throttle, mailer: Mailer
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth")
    base = str(settings.public_url).rstrip("/")
    language = settings.region_settings().language

    session = Annotated[SessionToken, Depends(signed_in(settings.session_key, sessions))]

    async def wait_until(start: float, extra: float = 0.0) -> None:
        await asyncio.sleep(max(0.0, settings.public_answer_seconds + extra - (time.monotonic() - start)))

    async def send(outgoing: Outgoing) -> None:
        link = {
            "verify_email": f"{base}/verify-email#token={outgoing.token}",
            "reset_password": f"{base}/reset-password#token={outgoing.token}",
            "already_registered": f"{base}/reset-password",
        }[outgoing.kind]
        minutes = str(int(RESET_PASSWORD_LINK.total_seconds() // 60))
        try:
            await mailer.send(
                mail(outgoing.kind, outgoing.language or language, outgoing.to, link=link, minutes=minutes)
            )
        except Exception as e:
            # Only the kind of error: the address is personal and the message could hold the server's name.
            log.warning("A mail could not be sent", extra={"mail": outgoing.kind, "error_kind": type(e).__name__})

    async def send_later(background: BackgroundTasks, outgoing: Outgoing | None) -> None:
        if outgoing is not None and await throttle.may_mail(outgoing.to):
            background.add_task(send, outgoing)

    @router.post("/sign-up", status_code=202, name="signUp")
    async def sign_up(body: SignUpBody, request: Request, background: BackgroundTasks) -> Response:
        start, ip = time.monotonic(), client_ip(settings, request)
        try:
            try:
                await throttle.check_request(ip)
            except Locked as e:
                raise too_many(e) from None
            outgoing = await asyncio.to_thread(accounts.sign_up, body.email, body.password, body.display_name, ip)
            await send_later(background, outgoing)
            return Response(status_code=202)
        finally:
            await wait_until(start)

    @router.post("/verify-email", status_code=204, name="verifyEmail")
    async def verify_email(body: TokenBody, request: Request) -> Response:
        await asyncio.to_thread(accounts.verify_email, body.token, client_ip(settings, request))
        return Response(status_code=204)

    @router.post("/sign-in", name="signIn")
    async def sign_in(body: SignInBody, request: Request, response: Response) -> SignInReply:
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
            set_cookies(
                response,
                settings.session_key,
                done.session_id,
                done.user_id,
                done.renewal_token,
                done.renewal_expires_at,
            )
            return SignInReply(status="signed_in")  # step 1.07 adds second_factor_needed
        finally:
            await wait_until(start)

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
