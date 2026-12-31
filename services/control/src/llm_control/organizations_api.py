"""Organizations, people, roles and invitations, and the platform owner's region pages, as the API file describes
them. Every route depends on the one Guard, which takes its permission from the API file (operations.py)."""

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from llm_control.access import SignedIn, signed_in
from llm_control.accounts import Outgoing
from llm_control.auth_api import Email, MailSender, Name, Token, client_ip
from llm_control.first_setup import FirstSetup
from llm_control.invitations import Invitations
from llm_control.operations import Acting, Guard
from llm_control.organizations import NewOrganization, Organizations
from llm_control.people import Giver, NewRole, People
from llm_control.permissions import NOT_FOUND
from llm_control.sessions import Sessions
from llm_control.settings import ControlSettings
from llm_control.sign_in_settings_api import SomeChange
from llm_control.throttle import Throttle
from llm_shared.etag import etag_of
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=200)]
PersonRole = Literal[
    "analyst",
    "auditor",
    "developer",
    "finance_admin",
    "organization_admin",
    "project_admin",
    "prompt_reader",
    "security_admin",
]
Slug = Annotated[str, StringConstraints(max_length=60, pattern=r"^[a-z0-9](-?[a-z0-9])*$")]
Money = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]
LocationCode = Annotated[str, StringConstraints(max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$")]


class OrganizationChange(SomeChange):
    name: Name | None = None
    display_currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    time_zone: Annotated[str, StringConstraints(max_length=60)] | None = None
    default_language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")] | None = None
    usage_retention_months: Annotated[int, Field(ge=1, le=120)] | None = None
    allow_email_sign_in: bool | None = None
    require_second_factor: bool | None = None


class MemberChange(BaseModel, extra="forbid"):
    status: Literal["active", "suspended"]


class RoleInput(BaseModel, extra="forbid"):
    user_id: UUID
    role_code: PersonRole
    project_id: UUID | None = None
    expires_at: AwareDatetime | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None


class InvitationInput(BaseModel, extra="forbid"):
    emails: Annotated[list[Email], Field(min_length=1, max_length=100)]
    role_code: PersonRole
    project_id: UUID | None = None
    team_id: UUID | None = None


class OrganizationInput(BaseModel, extra="forbid"):
    name: Name
    slug: Slug
    first_admin_email: Email
    monthly_budget_usd: Money | None = None
    model_ids: Annotated[list[UUID], Field(max_length=500)] = []


class Reason(BaseModel, extra="forbid"):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class TokenInput(BaseModel, extra="forbid"):
    token: Token


class LocationInput(BaseModel, extra="forbid"):
    code: LocationCode


def path_id(text: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise NOT_FOUND from None


def org_of(acting: Acting) -> UUID:
    assert acting.organization_id is not None
    return acting.organization_id


def with_etag(record: dict[str, Any], response: Response) -> dict[str, Any]:
    response.headers["ETag"] = etag_of(record)
    return record


def organizations_router(
    settings: ControlSettings,
    sessions: Sessions,
    guard: Guard,
    organizations: Organizations,
    people: People,
    invitations: Invitations,
    setup: FirstSetup,
    mails: MailSender,
    throttle: Throttle,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    acting_as = Annotated[Acting, Depends(guard)]
    me = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions))]

    async def send_invitations(background: BackgroundTasks, organization: str, made: list[tuple[str, str]]) -> None:
        for email, token in made:
            if await throttle.may_mail(email):
                outgoing = Outgoing("invitation", email, token, details={"organization": organization})
                background.add_task(mails.send, outgoing)

    # The organization -----------------------------------------------------------------------------------------

    ORG = "/organizations/{organization_id}"

    @router.get(ORG, name="getOrganization")
    async def get_organization(acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(people.organization, org_of(acting), acting.actor)
        return with_etag(found, response)

    @router.patch(ORG, name="changeOrganization")
    async def change_organization(
        acting: acting_as, body: OrganizationChange, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        found = await asyncio.to_thread(people.change_organization, org_of(acting), acting.actor, if_match, changes)
        return with_etag(found, response)

    # People ---------------------------------------------------------------------------------------------------

    @router.get(ORG + "/members", name="listMembers")
    async def list_members(
        acting: acting_as,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
        search: Annotated[str | None, Query(max_length=100)] = None,
        status: Literal["waiting", "active", "suspended"] | None = None,
        inactive_days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            people.list_members, org_of(acting), acting.actor, limit, cursor, search, status, inactive_days
        )
        return found.body()

    @router.get(ORG + "/member-names", name="listMemberNames")
    async def list_member_names(
        acting: acting_as,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
        search: Annotated[str | None, Query(max_length=100)] = None,
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(people.member_names, org_of(acting), acting.actor, limit, cursor, search)
        return found.body()

    @router.get(ORG + "/members/{user_id}", name="getMember")
    async def get_member(user_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(people.member, org_of(acting), acting.actor, path_id(user_id))
        return with_etag(found, response)

    @router.patch(ORG + "/members/{user_id}", name="changeMember")
    async def change_member(
        user_id: str, body: MemberChange, acting: acting_as, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            people.change_member, org_of(acting), acting.actor, path_id(user_id), if_match, body.status
        )
        return with_etag(found, response)

    @router.delete(ORG + "/members/{user_id}", status_code=204, name="removeMember")
    async def remove_member(user_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(people.remove_member, org_of(acting), acting.actor, path_id(user_id))
        return Response(status_code=204)

    @router.post(ORG + "/members/{user_id}/end-sessions", status_code=204, name="endMemberSessions")
    async def end_member_sessions(user_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(people.end_member_sessions, org_of(acting), acting.actor, path_id(user_id))
        return Response(status_code=204)

    # Roles ----------------------------------------------------------------------------------------------------

    @router.get(ORG + "/role-assignments", name="listRoleAssignments")
    async def list_roles(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(people.list_roles, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    @router.post(ORG + "/role-assignments", status_code=201, name="createRoleAssignment")
    async def give_role(body: RoleInput, acting: acting_as) -> dict[str, Any]:
        role = NewRole(body.user_id, body.role_code, body.project_id, body.expires_at, body.reason)
        giver = Giver(acting.actor, acting.permissions)
        return await asyncio.to_thread(people.give_role, org_of(acting), giver, role)

    @router.delete(ORG + "/role-assignments/{role_assignment_id}", status_code=204, name="removeRoleAssignment")
    async def take_role(role_assignment_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(people.take_role, org_of(acting), acting.actor, path_id(role_assignment_id))
        return Response(status_code=204)

    # Invitations ----------------------------------------------------------------------------------------------

    @router.get(ORG + "/invitations", name="listInvitations")
    async def list_invitations(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(people.list_invitations, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    @router.post(ORG + "/invitations", status_code=201, name="createInvitation")
    async def create_invitation(
        body: InvitationInput, acting: acting_as, background: BackgroundTasks
    ) -> dict[str, Any]:
        giver = Giver(acting.actor, acting.permissions)
        name, made = await asyncio.to_thread(
            people.invite, org_of(acting), giver, body.emails, body.role_code, body.project_id, body.team_id
        )
        await send_invitations(background, name, [(m.record["email"], m.token) for m in made])
        return {"items": [m.record for m in made]}

    @router.delete(ORG + "/invitations/{invitation_id}", status_code=204, name="removeInvitation")
    async def remove_invitation(invitation_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(people.remove_invitation, org_of(acting), acting.actor, path_id(invitation_id))
        return Response(status_code=204)

    @router.post("/me/invitations/accept", name="acceptInvitation")
    async def accept_invitation(body: TokenInput, session: me, request: Request) -> dict[str, UUID]:
        ip = client_ip(settings, request)
        org = await asyncio.to_thread(invitations.accept, session.user_id, session.session_id, body.token, ip)
        return {"organization_id": org}

    # The region -----------------------------------------------------------------------------------------------

    @router.get("/region/organizations", name="listOrganizations")
    async def list_organizations(
        acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        return (await asyncio.to_thread(organizations.list_organizations, acting.actor, limit, cursor)).body()

    @router.post("/region/organizations", status_code=201, name="createOrganization")
    async def create_organization(
        body: OrganizationInput, acting: acting_as, background: BackgroundTasks
    ) -> dict[str, Any]:
        new = NewOrganization(
            body.name,
            body.slug,
            body.first_admin_email,
            Decimal(body.monthly_budget_usd) if body.monthly_budget_usd is not None else None,
            body.model_ids,
        )
        finished = await asyncio.to_thread(setup.finished)
        created = await asyncio.to_thread(organizations.create, acting.actor, new, finished)
        await send_invitations(background, body.name, [(body.first_admin_email, created.invitation_token)])
        return created.organization

    @router.get("/region/organization-totals", name="listOrganizationTotals")
    async def organization_totals(
        acting: acting_as, since: Annotated[datetime, Query(alias="from")], until: datetime
    ) -> list[dict[str, Any]]:
        totals: list[dict[str, Any]] = await asyncio.to_thread(organizations.totals, acting.actor, since, until)
        return totals

    @router.post("/region/organizations/{organization_id}/suspend", name="suspendOrganization")
    async def suspend_organization(body: Reason, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(organizations.suspend, acting.actor, org_of(acting), body.reason)

    @router.post("/region/organizations/{organization_id}/restore", name="restoreOrganization")
    async def restore_organization(body: Reason, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(organizations.restore, acting.actor, org_of(acting), body.reason)

    @router.get("/region/emergency-accounts", name="listEmergencyAccounts")
    async def emergency_accounts(acting: acting_as) -> list[dict[str, Any]]:
        return await asyncio.to_thread(organizations.emergency_accounts, acting.actor)

    @router.get("/region/locations", name="listLocations")
    async def list_locations(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        return (await asyncio.to_thread(organizations.list_locations, acting.actor, limit, cursor)).body()

    @router.post("/region/locations", status_code=201, name="createLocation")
    async def create_location(body: LocationInput, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(organizations.create_location, acting.actor, body.code)

    @router.delete("/region/locations/{code}", status_code=204, name="removeLocation")
    async def remove_location(code: str, acting: acting_as) -> Response:
        await asyncio.to_thread(organizations.remove_location, acting.actor, code)
        return Response(status_code=204)

    return router
