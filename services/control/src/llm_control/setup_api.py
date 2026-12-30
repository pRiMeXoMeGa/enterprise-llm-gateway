"""The first setup of a region: open the link, create the first platform owner, name an emergency account."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel

from llm_control.access import SignedIn, signed_in
from llm_control.auth_api import Email, MailSender, Name, Password, Token, client_ip, too_many
from llm_control.devices import device_name
from llm_control.first_setup import FirstSetup
from llm_control.session_cookie import set_cookies
from llm_control.sessions import Sessions
from llm_control.settings import ControlSettings
from llm_control.throttle import Locked, Throttle


class TokenBody(BaseModel, extra="forbid"):
    token: Token


class OwnerBody(BaseModel, extra="forbid"):
    token: Token
    display_name: Name
    email: Email
    password: Password


class EmergencyBody(BaseModel, extra="forbid"):
    display_name: Name
    email: Email


def setup_router(
    settings: ControlSettings,
    sessions: Sessions,
    setup: FirstSetup,
    throttle: Throttle,
    mails: MailSender,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/setup")
    # Marked x-second-factor: the owner must have a second step, and have used it in the last 10 minutes.
    confirmed = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions, confirm=True))]

    async def not_too_often(request: Request) -> None:
        try:
            await throttle.check_request(client_ip(settings, request))
        except Locked as e:
            raise too_many(e) from None

    @router.post("/open", name="openSetupLink")
    async def open_setup_link(body: TokenBody, request: Request) -> dict[str, Any]:
        await not_too_often(request)
        expires = await asyncio.to_thread(setup.check_link, body.token)
        return {"region": setup.region, "expires_at": expires}

    @router.post("/owner", status_code=201, name="createFirstOwner")
    async def create_first_owner(body: OwnerBody, request: Request) -> Response:
        await not_too_often(request)
        ip, device = client_ip(settings, request), device_name(request.headers.get("user-agent"))
        opened = await asyncio.to_thread(
            setup.create_owner, body.token, body.display_name, body.email, body.password, ip, device
        )
        response = Response(status_code=201)
        set_cookies(
            response,
            settings.session_key,
            opened.session_id,
            opened.user_id,
            opened.renewal_token,
            opened.renewal_expires_at,
        )
        return response

    @router.post("/emergency-account", status_code=202, name="createEmergencyAccount")
    async def create_emergency_account(
        body: EmergencyBody, request: Request, background: BackgroundTasks, session: confirmed
    ) -> Response:
        ip = client_ip(settings, request)
        outgoing = await asyncio.to_thread(
            setup.create_emergency_account, session.user_id, session.session_id, body.display_name, body.email, ip
        )
        background.add_task(mails.send, outgoing)
        return Response(status_code=202)

    return router
