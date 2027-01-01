"""The one permission check of every operation on an organization or on the region.

Each route depends on a Guard. The Guard finds the route's operation by its name, which is the operationId in
the API file, and takes from the API file the permission it needs and whether it asks for a recent code
(x-permission and x-second-factor). So no route chooses its own permission, and a route whose operation is not
in the API file does not start: Control's image has no API file, so the API builder writes data/operations.json
beside this module, and a test checks that both say the same.

- region.manage: platform owners only. Everyone else gets 404, so nobody learns that region pages exist.
- Any other permission: in the organization of the address, as permissions.py decides. 404 for someone who
  is not a member, 403 for a member without the permission. A member's refused try is written in the organization's
  log; someone outside leaves nothing there, so nobody can fill another customer's log.
- A role for one project (project admin, developer) counts only for the operations in PROJECT_SCOPED, and there
  only for its projects: Acting.projects names them, and the operation treats any other project as missing.
  A few operations of the whole organization, in FOR_ANY_PROJECT_ROLE, also open to a project role with the
  permission in any of its projects: they show nothing that belongs to one project.
"""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute

from llm_control.access import SignedIn, SignInCheck, signed_in
from llm_control.auth_api import client_ip
from llm_control.database import Actor
from llm_control.permissions import NOT_ALLOWED, NOT_FOUND, Permissions
from llm_control.sessions import Sessions
from llm_control.settings import ControlSettings

REGION = "region.manage"
# The operations that know projects: a project role counts for them, in its own projects only.
PROJECT_SCOPED = frozenset(
    {
        "listProjects",
        "getProject",
        "changeProject",
        "listTeams",
        "createTeam",
        "getTeam",
        "changeTeam",
        "removeTeam",
        "replaceTeamMembers",
        "listTeamMembers",
        "listServiceAccounts",
        "createServiceAccount",
        "getServiceAccount",
        "changeServiceAccount",
        "removeServiceAccount",
        "listWorkloadIdentities",
        "createWorkloadIdentity",
        "removeWorkloadIdentity",
        "listApiKeys",
        "createApiKey",
        "rotateApiKey",
        "revokeApiKey",
    }
)
# Open to a project role in any of its projects: the names of active people, for choosing team members.
FOR_ANY_PROJECT_ROLE = frozenset({"listMemberNames"})


@dataclass(frozen=True)
class Need:
    permission: str  # one name, or several joined by " or ": any one of them is enough
    second_factor: bool

    def met_by(self, held: frozenset[str]) -> bool:
        return any(name in held for name in self.permission.split(" or "))


@cache
def operations() -> dict[str, Need]:
    """What each operation of the API file needs, by operationId."""
    text = (files("llm_control") / "data" / "operations.json").read_text(encoding="utf-8")
    return {name: Need(n["permission"], n["second_factor"]) for name, n in json.loads(text).items()}


@dataclass(frozen=True)
class Acting:
    """Someone checked for one operation: who they are, where, and everything they may do there."""

    me: SignedIn
    actor: Actor
    organization_id: UUID | None  # None for work on the whole region
    permissions: frozenset[str]  # for the whole organization
    is_platform_owner: bool
    # None: the whole organization. Otherwise only these projects, where a project role gives the permission.
    projects: frozenset[UUID] | None = None


def organization_in(request: Request) -> UUID | None:
    text = request.path_params.get("organization_id")
    if text is None:
        return None
    try:
        return UUID(text)
    except ValueError:
        raise NOT_FOUND from None


class Guard:
    """The dependency of every route of an organization or of the region."""

    def __init__(
        self,
        settings: ControlSettings,
        sessions: Sessions,
        permissions: Permissions,
        refused: Callable[[UUID, Actor, str], None],
    ) -> None:
        self._settings = settings
        self._permissions = permissions
        self._refused = refused  # writes a member's refused try in the organization's own log
        self._plain = signed_in(settings.session_key, sessions)
        self._confirm = signed_in(settings.session_key, sessions, confirm=True)

    @staticmethod
    def need(route: APIRoute) -> Need:
        found = operations().get(route.name)
        if found is None:
            raise LookupError(f"The route {route.name!r} is not an operation of the API file.")
        return found

    def sign_in_check(self, need: Need) -> SignInCheck:
        return self._confirm if need.second_factor else self._plain

    async def __call__(self, request: Request) -> Acting:
        need = self.need(request.scope["route"])
        me = await self.sign_in_check(need)(request)
        actor = Actor("user", me.user_id, client_ip(self._settings, request) or None, me.session_id)
        organization_id = organization_in(request)
        owner = await asyncio.to_thread(self._permissions.is_platform_owner, me.user_id)
        if need.permission == REGION:
            if not owner:
                raise NOT_FOUND
            return Acting(me, actor, organization_id, frozenset({REGION}), True)
        if organization_id is None:
            if need.permission == "signed_in":  # the same for every signed-in person, such as the model catalog
                return Acting(me, actor, None, frozenset(), owner)
            raise LookupError(f"{request.scope['route'].name!r} needs {need.permission} without an organization.")
        found = await asyncio.to_thread(self._permissions.of, me.user_id, organization_id)
        if found is None:
            raise NOT_FOUND
        if need.met_by(found):
            return Acting(me, actor, organization_id, found, owner)
        if request.scope["route"].name in PROJECT_SCOPED | FOR_ANY_PROJECT_ROLE:
            grants = await asyncio.to_thread(self._permissions.in_projects, me.user_id, organization_id)
            projects = frozenset().union(*(grants.get(p, frozenset()) for p in need.permission.split(" or ")))
            if projects:
                return Acting(me, actor, organization_id, found, owner, projects)
        await asyncio.to_thread(self._refused, organization_id, actor, request.scope["route"].name)
        raise NOT_ALLOWED


def api_routes(app: FastAPI) -> list[APIRoute]:
    """Every APIRoute of an app, also those inside included routers, which FastAPI keeps one level down."""
    found: list[APIRoute] = []

    def walk(routes: Sequence[BaseRoute]) -> None:
        for route in routes:
            if isinstance(route, APIRoute):
                found.append(route)
            elif (inner := getattr(route, "original_router", None)) is not None:
                walk(inner.routes)
            elif (inner_routes := getattr(route, "routes", None)) is not None:
                walk(inner_routes)

    walk(app.routes)
    return found


def guarded(route: APIRoute) -> bool:
    return any(isinstance(d.call, Guard) for d in route.dependant.dependencies)


def check_routes(routes: list[APIRoute]) -> None:
    """At start: every route of an organization or the region is guarded and is an operation of the API file."""
    for route in routes:
        if route.path.startswith(("/api/v1/organizations/", "/api/v1/region/")):
            if not guarded(route):
                raise LookupError(f"The route {route.name!r} has no permission check.")
            Guard.need(route)
