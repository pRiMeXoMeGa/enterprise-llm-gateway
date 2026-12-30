"""An organization's company sign-in settings, as the API file describes them: domains, Microsoft tenants and
role links. Each route's permission, and whether it asks for a recent code, come from the API file through the
one Guard (operations.py)."""

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from llm_control.operations import Acting, Guard
from llm_control.permissions import NOT_FOUND
from llm_control.sign_in_settings import RoleLink, SignInSettings
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

DomainName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)]
EntraRole = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=200)]


class SomeChange(BaseModel, extra="forbid"):
    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> SomeChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class DomainInput(BaseModel, extra="forbid"):
    domain: DomainName
    require_microsoft: bool = False


class DomainChange(SomeChange):
    domain: DomainName | None = None
    require_microsoft: bool | None = None


class TenantChange(SomeChange):
    """The tenant's ID never changes by hand: approving another one means signing in from it."""

    create_users_on_first_sign_in: bool | None = None


class RoleLinkInput(BaseModel, extra="forbid"):
    tenant_id: UUID
    entra_role: EntraRole
    role_code: Annotated[str, StringConstraints(max_length=40)]


def _id(text: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise NOT_FOUND from None


def sign_in_settings_router(guard: Guard, sign_in: SignInSettings) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    acting_as = Annotated[Acting, Depends(guard)]

    def org(acting: Acting) -> UUID:
        assert acting.organization_id is not None
        return acting.organization_id

    def with_etag(record: dict[str, Any], response: Response) -> dict[str, Any]:
        response.headers["ETag"] = record["etag"]
        return record

    # Domains -------------------------------------------------------------------------------------------------

    @router.get("/domains", name="listDomains")
    async def list_domains(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(sign_in.list_domains, org(acting), acting.actor, limit, cursor)
        return found.body()

    @router.post("/domains", status_code=201, name="createDomain")
    async def create_domain(body: DomainInput, acting: acting_as, response: Response) -> dict[str, Any]:
        record = await asyncio.to_thread(
            sign_in.create_domain, org(acting), acting.actor, body.domain, body.require_microsoft
        )
        return with_etag(record, response)

    @router.patch("/domains/{domain}", name="changeDomain")
    async def change_domain(
        domain: str,
        body: DomainChange,
        acting: acting_as,
        response: Response,
        if_match: IfMatch = None,
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        record = await asyncio.to_thread(sign_in.change_domain, org(acting), acting.actor, domain, if_match, changes)
        return with_etag(record, response)

    @router.post("/domains/{domain}/verify", name="verifyDomain")
    async def verify_domain(domain: str, acting: acting_as, response: Response) -> dict[str, Any]:
        return with_etag(await sign_in.verify_domain(org(acting), acting.actor, domain), response)

    @router.delete("/domains/{domain}", status_code=204, name="removeDomain")
    async def remove_domain(domain: str, acting: acting_as) -> Response:
        await asyncio.to_thread(sign_in.remove_domain, org(acting), acting.actor, domain)
        return Response(status_code=204)

    # Microsoft tenants ---------------------------------------------------------------------------------------

    @router.get("/microsoft-tenants", name="listMicrosoftTenants")
    async def list_tenants(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(sign_in.list_tenants, org(acting), acting.actor, limit, cursor)
        return found.body()

    @router.patch("/microsoft-tenants/{microsoft_tenant_id}", name="changeMicrosoftTenant")
    async def change_tenant(
        microsoft_tenant_id: str,
        body: TenantChange,
        acting: acting_as,
        response: Response,
        if_match: IfMatch = None,
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        record = await asyncio.to_thread(
            sign_in.change_tenant, org(acting), acting.actor, _id(microsoft_tenant_id), if_match, changes
        )
        return with_etag(record, response)

    @router.delete("/microsoft-tenants/{microsoft_tenant_id}", status_code=204, name="removeMicrosoftTenant")
    async def remove_tenant(microsoft_tenant_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(sign_in.remove_tenant, org(acting), acting.actor, _id(microsoft_tenant_id))
        return Response(status_code=204)

    # Role links ----------------------------------------------------------------------------------------------

    @router.get("/microsoft-roles", name="listMicrosoftRoles")
    async def list_roles(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(sign_in.list_roles, org(acting), acting.actor, limit, cursor)
        return found.body()

    @router.put("/microsoft-roles", status_code=204, name="replaceMicrosoftRoles")
    async def replace_roles(
        body: Annotated[list[RoleLinkInput], Field(max_length=500)],
        acting: acting_as,
    ) -> Response:
        links = [RoleLink(x.tenant_id, x.entra_role, x.role_code) for x in body]
        await asyncio.to_thread(sign_in.replace_roles, org(acting), acting.actor, links, acting.permissions)
        return Response(status_code=204)

    return router
