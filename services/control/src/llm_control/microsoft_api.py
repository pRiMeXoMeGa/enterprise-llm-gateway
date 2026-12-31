"""Microsoft company sign-in, as the API file describes it: startMicrosoftSignIn, finishMicrosoftSignIn and
linkMicrosoft.

The browser goes to Microsoft and back, so these answers are redirects, never pages. A problem sends the person
to the website's sign-in page (or their account page, when linking) with a short error code after #, which the
page turns into words. The reason itself goes only to the log, without anything personal.

A sign-in that waits at Microsoft is tied to the browser that started it by the cookie __Host-microsoft, which
lasts 10 minutes. So nobody can send someone else a link that signs them in to an account of the sender's.
"""

import asyncio
import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from redis.asyncio import Redis

from llm_control.access import SignedIn, signed_in
from llm_control.auth_api import client_ip, too_many
from llm_control.database import Actor
from llm_control.devices import device_name
from llm_control.microsoft import Microsoft, MicrosoftPerson, MicrosoftRefused, new_secret
from llm_control.microsoft_accounts import CodeNeeded, MicrosoftAccounts
from llm_control.operations import Acting, Guard
from llm_control.pending_sign_in import WAITS_SECONDS, PendingSignIns
from llm_control.permissions import Permissions
from llm_control.session_cookie import set_cookies, set_second_step_cookie
from llm_control.sessions import Sessions
from llm_control.settings import ControlSettings
from llm_control.sign_in_settings import SignInSettings
from llm_control.throttle import Locked, Throttle
from llm_shared.errors import ApiError

log = logging.getLogger(__name__)

BROWSER_COOKIE = "__Host-microsoft"
WAITS_AT_MICROSOFT = 600
NOT_SET_UP = ApiError(409, "microsoft_not_set_up", "Microsoft sign-in is not set up in this region.")

type Purpose = Literal["sign_in", "link", "approve_tenant"]


@dataclass(frozen=True)
class AtMicrosoft:
    """A sign-in waiting at Microsoft."""

    verifier: str
    nonce: str
    browser: str  # fingerprint of the browser cookie
    purpose: Purpose
    return_to: str
    user_id: UUID | None = None  # who links, or who approves a tenant
    session_id: UUID | None = None
    organization_id: UUID | None = None  # the organization that approves the tenant
    create_users: bool = True


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _key(state: str) -> str:
    return "auth:microsoft:" + _fingerprint(state)


def safe_return(path: str | None, default: str = "/") -> str:
    """Only a path inside this website, so the sign-in can never send someone to another site."""
    if not path or len(path) > 500 or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return default
    if any(ord(c) < 0x20 or c == "\x7f" for c in path):
        return default
    return path


def _id(value: object) -> UUID | None:
    return UUID(str(value)) if value else None


class Waits:
    def __init__(self, store: Redis) -> None:
        self._store = store

    async def put(self, state: str, waiting: AtMicrosoft) -> None:
        value = {
            "v": waiting.verifier,
            "n": waiting.nonce,
            "b": waiting.browser,
            "p": waiting.purpose,
            "r": waiting.return_to,
            "u": str(waiting.user_id) if waiting.user_id else None,
            "s": str(waiting.session_id) if waiting.session_id else None,
            "o": str(waiting.organization_id) if waiting.organization_id else None,
            "c": waiting.create_users,
        }
        await self._store.set(_key(state), json.dumps(value), ex=WAITS_AT_MICROSOFT)

    async def take(self, state: str | None) -> AtMicrosoft | None:
        """Each one works once: taken out as it is read."""
        if not state or len(state) > 200:
            return None
        found = await self._store.getdel(_key(state))
        if found is None:
            return None
        d = json.loads(found)
        return AtMicrosoft(
            d["v"], d["n"], d["b"], d["p"], d["r"], _id(d["u"]), _id(d["s"]), _id(d.get("o")), bool(d.get("c", True))
        )


def _set_browser_cookie(response: Response, value: str) -> None:
    # Lax, not Strict: the browser must send it when Microsoft sends the person back here.
    response.set_cookie(
        BROWSER_COOKIE, value, max_age=WAITS_AT_MICROSOFT, path="/", secure=True, httponly=True, samesite="lax"
    )


class TenantApproval(BaseModel, extra="forbid"):
    """No tenant ID: it comes from Microsoft, when an administrator signs in from the tenant."""

    create_users_on_first_sign_in: bool = True


def settings_page(organization_id: UUID) -> str:
    return f"/organizations/{organization_id}/sign-in-settings"


def microsoft_router(
    settings: ControlSettings,
    microsoft: Microsoft | None,
    accounts: MicrosoftAccounts,
    sessions: Sessions,
    throttle: Throttle,
    pending: PendingSignIns,
    store: Redis,
    permissions: Permissions,
    sign_in_settings: SignInSettings,
    guard: Guard,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    waits = Waits(store)
    base = str(settings.public_url).rstrip("/")
    confirmed = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions, confirm=True))]

    def to_website(path: str, error: str | None = None) -> RedirectResponse:
        address = base + path + (f"#error={error}" if error else "")
        response = RedirectResponse(address, status_code=302)
        response.delete_cookie(BROWSER_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    async def go_to_microsoft(waiting: AtMicrosoft) -> str:
        assert microsoft is not None
        state = new_secret()
        await waits.put(state, waiting)
        # Linking and approving ask Microsoft for the password again: they act for a signed-in person.
        return microsoft.sign_in_address(state, waiting.nonce, waiting.verifier, again=waiting.purpose != "sign_in")

    def waiting_for(
        purpose: Purpose, return_to: str, me: SignedIn | None = None, **more: Any
    ) -> tuple[AtMicrosoft, str]:
        browser = new_secret()
        waiting = AtMicrosoft(
            new_secret(),
            new_secret(),
            _fingerprint(browser),
            purpose,
            return_to,
            me.user_id if me else None,
            me.session_id if me else None,
            **more,
        )
        return waiting, browser

    @router.get("/auth/methods", name="listSignInMethods")
    async def methods() -> dict[str, bool | str]:
        """So the website shows the Microsoft button only when Microsoft sign-in is set up, and names the region."""
        return {"microsoft": microsoft is not None, "email": True, "region": settings.region}

    @router.get("/auth/microsoft/start", status_code=302, name="startMicrosoftSignIn")
    async def start(request: Request, return_to: Annotated[str | None, Query(max_length=500)] = None) -> Response:
        if microsoft is None:
            return to_website("/sign-in", "microsoft_not_set_up")
        try:
            await throttle.check_request(client_ip(settings, request))
        except Locked as e:
            raise too_many(e) from None
        waiting, browser = waiting_for("sign_in", safe_return(return_to))
        response = RedirectResponse(await go_to_microsoft(waiting), status_code=302)
        _set_browser_cookie(response, browser)
        return response

    async def still_signed_in(waiting: AtMicrosoft) -> bool:
        assert waiting.user_id is not None and waiting.session_id is not None
        return await asyncio.to_thread(sessions.state, waiting.session_id, waiting.user_id) is not None

    async def approve(waiting: AtMicrosoft, person: MicrosoftPerson, ip: str) -> RedirectResponse:
        """The tenant is the one Microsoft just signed this administrator in from: nothing else can be approved."""
        assert waiting.organization_id is not None and waiting.user_id is not None
        page = waiting.return_to
        if not await still_signed_in(waiting):
            return to_website("/sign-in", "not_signed_in")
        allowed = await asyncio.to_thread(permissions.of, waiting.user_id, waiting.organization_id)
        if allowed is None or "sign_in.manage" not in allowed:
            return to_website(page, "not_allowed")
        actor = Actor("user", waiting.user_id, ip or None, waiting.session_id)
        await asyncio.to_thread(
            sign_in_settings.create_tenant, waiting.organization_id, actor, person.tenant_id, waiting.create_users
        )
        return to_website(page)

    @router.get("/auth/microsoft/callback", status_code=302, name="finishMicrosoftSignIn")
    async def finish(
        request: Request,
        code: Annotated[str | None, Query(max_length=4000)] = None,
        state: Annotated[str | None, Query(max_length=200)] = None,
        error: Annotated[str | None, Query(max_length=200)] = None,
    ) -> Response:
        ip = client_ip(settings, request)
        waiting = await waits.take(state)
        browser = request.cookies.get(BROWSER_COOKIE) or ""
        if microsoft is None:
            return to_website("/sign-in", "microsoft_not_set_up")
        if waiting is None or not hmac.compare_digest(waiting.browser, _fingerprint(browser)):
            return to_website("/sign-in", "sign_in_expired")
        back = "/sign-in" if waiting.purpose == "sign_in" else waiting.return_to
        if error is not None or not code:
            return to_website(back, "microsoft_cancelled")
        try:
            person = await microsoft.person(code, waiting.verifier, waiting.nonce)
        except MicrosoftRefused as e:
            log.warning("A Microsoft sign-in was refused", extra={"reason": e.reason})
            return to_website(back, "microsoft_refused")
        device = device_name(request.headers.get("user-agent"))
        try:
            if waiting.purpose == "approve_tenant":
                return await approve(waiting, person, ip)
            if waiting.purpose == "link":
                assert waiting.user_id is not None and waiting.session_id is not None
                if not await still_signed_in(waiting):
                    return to_website("/sign-in", "not_signed_in")
                await asyncio.to_thread(accounts.link, waiting.user_id, waiting.session_id, person, ip)
                return to_website(waiting.return_to)
            done = await asyncio.to_thread(accounts.sign_in, person, ip, device)
        except ApiError as e:
            return to_website(back, e.code)
        if isinstance(done, CodeNeeded):
            token = await pending.start(done.user_id, None, device, "microsoft")
            response = to_website("/sign-in/second-step?return_to=" + quote(waiting.return_to, safe="/"))
            set_second_step_cookie(response, token, WAITS_SECONDS)
            return response
        response = to_website(waiting.return_to)
        set_cookies(
            response, settings.session_key, done.session_id, done.user_id, done.renewal_token, done.renewal_expires_at
        )
        return response

    @router.post("/me/microsoft-link", name="linkMicrosoft")
    async def link(me: confirmed, response: Response) -> dict[str, str]:
        if microsoft is None:
            raise NOT_SET_UP
        waiting, browser = waiting_for("link", "/account", me)
        address = await go_to_microsoft(waiting)
        _set_browser_cookie(response, browser)
        return {"address": address}

    @router.post("/organizations/{organization_id}/microsoft-tenants", name="createMicrosoftTenant")
    async def approve_tenant(
        body: TenantApproval, acting: Annotated[Acting, Depends(guard)], response: Response
    ) -> dict[str, str]:
        org = acting.organization_id
        assert org is not None
        if microsoft is None:
            raise NOT_SET_UP
        waiting, browser = waiting_for(
            "approve_tenant",
            settings_page(org),
            acting.me,
            organization_id=org,
            create_users=body.create_users_on_first_sign_in,
        )
        address = await go_to_microsoft(waiting)
        _set_browser_cookie(response, browser)
        return {"address": address}

    return router
