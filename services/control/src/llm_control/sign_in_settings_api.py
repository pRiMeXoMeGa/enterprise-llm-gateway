"""An organization's company sign-in settings, as the API file describes them: domains, Microsoft tenants and
role links. Reading needs organization.read, changing needs sign_in.manage, and the changes marked
x-second-factor ask for a recent code."""

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from llm_control.access import SignedIn, signed_in
from llm_control.auth_api import client_ip
from llm_control.database import Actor
from llm_control.permissions import NOT_FOUND, Allowed, Permissions
from llm_control.sessions import Sessions
from llm_control.settings import ControlSettings
from llm_control.sign_in_settings import RoleLink, SignInSettings
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

DomainName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)]
EntraRole = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=200)]


class _SomeChange(BaseModel, extra="forbid"):
    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> _SomeChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class DomainInput(BaseModel, extra="forbid"):
    domain: DomainName
    require_microsoft: bool = False


class DomainChange(_SomeChange):
    domain: DomainName | None = None
    require_microsoft: bool | None = None


class TenantInput(BaseModel, extra="forbid"):
    tenant_id: UUID
    create_users_on_first_sign_in: bool = True


class TenantChange(_SomeChange):
    tenant_id: UUID | None = None
    create_users_on_first_sign_in: bool | None = None


class RoleLinkInput(BaseModel, extra="forbid"):
    tenant_id: UUID
    entra_role: EntraRole
    role_code: Annotated[str, StringConstraints(max_length=40)]


def _org(text: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise NOT_FOUND from None


def sign_in_settings_router(
    settings: ControlSettings, sessions: Sessions, permissions: Permissions, sign_in: SignInSettings
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    me = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions))]
    confirmed = Annotated[SignedIn, Depends(signed_in(settings.session_key, sessions, confirm=True))]

    async def allowed(session: SignedIn, organization_id: str, permission: str, request: Request) -> Actor:
        found: Allowed = await permissions.check(session, _org(organization_id), permission)
        return Actor("user", found.user_id, client_ip(settings, request) or None, found.session_id)

    def with_etag(record: dict[str, Any], response: Response) -> dict[str, Any]:
        response.headers["ETag"] = record["etag"]
        return record

    # Domains -------------------------------------------------------------------------------------------------

    @router.get("/domains", name="listDomains")
    async def list_domains(
        organization_id: str, session: me, request: Request, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "organization.read", request)
        found = await asyncio.to_thread(sign_in.list_domains, _org(organization_id), actor, limit, cursor)
        return found.body()

    @router.post("/domains", status_code=201, name="createDomain")
    async def create_domain(
        organization_id: str, body: DomainInput, session: confirmed, request: Request, response: Response
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        record = await asyncio.to_thread(
            sign_in.create_domain, _org(organization_id), actor, body.domain, body.require_microsoft
        )
        return with_etag(record, response)

    @router.patch("/domains/{domain}", name="changeDomain")
    async def change_domain(
        organization_id: str,
        domain: str,
        body: DomainChange,
        session: confirmed,
        request: Request,
        response: Response,
        if_match: IfMatch = None,
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        changes = body.model_dump(exclude_unset=True)
        record = await asyncio.to_thread(sign_in.change_domain, _org(organization_id), actor, domain, if_match, changes)
        return with_etag(record, response)

    @router.post("/domains/{domain}/verify", name="verifyDomain")
    async def verify_domain(
        organization_id: str, domain: str, session: me, request: Request, response: Response
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        return with_etag(await sign_in.verify_domain(_org(organization_id), actor, domain), response)

    @router.delete("/domains/{domain}", status_code=204, name="removeDomain")
    async def remove_domain(organization_id: str, domain: str, session: confirmed, request: Request) -> Response:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        await asyncio.to_thread(sign_in.remove_domain, _org(organization_id), actor, domain)
        return Response(status_code=204)

    # Microsoft tenants ---------------------------------------------------------------------------------------

    @router.get("/microsoft-tenants", name="listMicrosoftTenants")
    async def list_tenants(
        organization_id: str, session: me, request: Request, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "organization.read", request)
        found = await asyncio.to_thread(sign_in.list_tenants, _org(organization_id), actor, limit, cursor)
        return found.body()

    @router.post("/microsoft-tenants", status_code=201, name="createMicrosoftTenant")
    async def create_tenant(
        organization_id: str, body: TenantInput, session: confirmed, request: Request, response: Response
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        record = await asyncio.to_thread(
            sign_in.create_tenant, _org(organization_id), actor, body.tenant_id, body.create_users_on_first_sign_in
        )
        return with_etag(record, response)

    @router.patch("/microsoft-tenants/{microsoft_tenant_id}", name="changeMicrosoftTenant")
    async def change_tenant(
        organization_id: str,
        microsoft_tenant_id: str,
        body: TenantChange,
        session: confirmed,
        request: Request,
        response: Response,
        if_match: IfMatch = None,
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        changes = body.model_dump(exclude_unset=True)
        record = await asyncio.to_thread(
            sign_in.change_tenant, _org(organization_id), actor, _org(microsoft_tenant_id), if_match, changes
        )
        return with_etag(record, response)

    @router.delete("/microsoft-tenants/{microsoft_tenant_id}", status_code=204, name="removeMicrosoftTenant")
    async def remove_tenant(
        organization_id: str, microsoft_tenant_id: str, session: confirmed, request: Request
    ) -> Response:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        await asyncio.to_thread(sign_in.remove_tenant, _org(organization_id), actor, _org(microsoft_tenant_id))
        return Response(status_code=204)

    # Role links ----------------------------------------------------------------------------------------------

    @router.get("/microsoft-roles", name="listMicrosoftRoles")
    async def list_roles(
        organization_id: str, session: me, request: Request, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        actor = await allowed(session, organization_id, "organization.read", request)
        found = await asyncio.to_thread(sign_in.list_roles, _org(organization_id), actor, limit, cursor)
        return found.body()

    @router.put("/microsoft-roles", status_code=204, name="replaceMicrosoftRoles")
    async def replace_roles(
        organization_id: str,
        body: Annotated[list[RoleLinkInput], Field(max_length=500)],
        session: confirmed,
        request: Request,
    ) -> Response:
        actor = await allowed(session, organization_id, "sign_in.manage", request)
        links = [RoleLink(x.tenant_id, x.entra_role, x.role_code) for x in body]
        await asyncio.to_thread(sign_in.replace_roles, _org(organization_id), actor, links)
        return Response(status_code=204)

    return router
