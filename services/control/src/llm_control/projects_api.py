"""Projects, teams, service accounts and workload identities, as the API file describes them. Every route depends on
the one Guard (operations.py). A project role counts here only in its own projects: Acting.projects names them."""

import asyncio
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from llm_control.auth_api import Name
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import IfMatch, org_of, path_id, with_etag
from llm_control.projects import Projects
from llm_control.sign_in_settings_api import SomeChange
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

Environment = Literal["development", "test", "production"]
DataLevel = Literal["public", "internal", "confidential", "restricted"]
Logging = Literal["off", "failed", "sampled", "redacted", "full"]
Mismatch = Literal["adjust", "reject"]
Active = Literal["active", "archived"]
AccountStatus = Literal["active", "suspended", "removed"]
CostCentre = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Retention = Annotated[int, Field(ge=1, le=3650)]
OutputLimit = Annotated[int, Field(ge=1, le=1_000_000)]
# An issuer, subject or audience is compared exactly with what a token says, so it is kept exactly as given.
TokenText = Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"^[^\x00-\x20\x7f]+$")]


class ProjectInput(BaseModel, extra="forbid"):
    name: Name
    owner_id: UUID
    cost_centre: CostCentre | None = None
    environment: Environment = "production"
    status: Active = "active"
    data_level: DataLevel = "internal"
    content_logging: Logging = "off"
    content_retention_days: Retention = 30
    on_mismatch: Mismatch = "reject"
    default_max_output_tokens: OutputLimit = 8000
    route_ids: Annotated[list[UUID], Field(max_length=100)] = []


class ProjectChange(BaseModel, extra="forbid"):
    name: Name | None = None
    owner_id: UUID | None = None
    cost_centre: CostCentre | None = None  # the one field that may be emptied
    environment: Environment | None = None
    status: Active | None = None
    data_level: DataLevel | None = None
    content_logging: Logging | None = None
    content_retention_days: Retention | None = None
    on_mismatch: Mismatch | None = None
    default_max_output_tokens: OutputLimit | None = None

    @model_validator(mode="after")
    def something_and_nothing_empty(self) -> ProjectChange:
        if not self.model_fields_set:
            raise ValueError("Send at least one change.")
        for field in self.model_fields_set - {"cost_centre"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class TeamInput(BaseModel, extra="forbid"):
    project_id: UUID
    name: Name
    status: Active = "active"


class TeamChange(SomeChange):
    project_id: UUID | None = None
    name: Name | None = None
    status: Active | None = None


class TeamMemberInput(BaseModel, extra="forbid"):
    user_id: UUID
    is_lead: bool = False


class ServiceAccountInput(BaseModel, extra="forbid"):
    project_id: UUID
    name: Name
    owner_id: UUID
    status: Literal["active", "suspended"] = "active"  # removed is only for one that exists


class ServiceAccountChange(SomeChange):
    project_id: UUID | None = None
    name: Name | None = None
    owner_id: UUID | None = None
    status: AccountStatus | None = None


class WorkloadIdentityInput(BaseModel, extra="forbid"):
    issuer: TokenText
    subject: TokenText
    audience: TokenText | None = None  # only this organization's own: see Projects.audience


def projects_router(guard: Guard, projects: Projects) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    acting_as = Annotated[Acting, Depends(guard)]

    # Projects -------------------------------------------------------------------------------------------------

    @router.get("/projects", name="listProjects")
    async def list_projects(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.list_projects, org_of(acting), acting.actor, acting.projects, limit, cursor
        )
        return found.body()

    @router.post("/projects", status_code=201, name="createProject")
    async def create_project(body: ProjectInput, acting: acting_as, response: Response) -> dict[str, Any]:
        fields = body.model_dump(exclude={"route_ids"}, exclude_unset=True) | {"owner_id": body.owner_id}
        made = await asyncio.to_thread(projects.create_project, org_of(acting), acting.actor, fields, body.route_ids)
        return with_etag(made, response)

    @router.get("/projects/{project_id}", name="getProject")
    async def get_project(project_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.project, org_of(acting), acting.actor, acting.projects, path_id(project_id)
        )
        return with_etag(found, response)

    @router.patch("/projects/{project_id}", name="changeProject")
    async def change_project(
        project_id: str, body: ProjectChange, acting: acting_as, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        found = await asyncio.to_thread(
            projects.change_project,
            org_of(acting),
            acting.actor,
            acting.projects,
            path_id(project_id),
            if_match,
            changes,
        )
        return with_etag(found, response)

    # Teams ----------------------------------------------------------------------------------------------------

    @router.get("/teams", name="listTeams")
    async def list_teams(
        acting: acting_as, project_id: UUID | None = None, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.list_teams, org_of(acting), acting.actor, acting.projects, project_id, limit, cursor
        )
        return found.body()

    @router.post("/teams", status_code=201, name="createTeam")
    async def create_team(body: TeamInput, acting: acting_as, response: Response) -> dict[str, Any]:
        made = await asyncio.to_thread(
            projects.create_team, org_of(acting), acting.actor, acting.projects, body.project_id, body.name, body.status
        )
        return with_etag(made, response)

    @router.get("/teams/{team_id}", name="getTeam")
    async def get_team(team_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(projects.team, org_of(acting), acting.actor, acting.projects, path_id(team_id))
        return with_etag(found, response)

    @router.patch("/teams/{team_id}", name="changeTeam")
    async def change_team(
        team_id: str, body: TeamChange, acting: acting_as, response: Response, if_match: IfMatch = None
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        found = await asyncio.to_thread(
            projects.change_team, org_of(acting), acting.actor, acting.projects, path_id(team_id), if_match, changes
        )
        return with_etag(found, response)

    @router.delete("/teams/{team_id}", status_code=204, name="removeTeam")
    async def remove_team(team_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(projects.remove_team, org_of(acting), acting.actor, acting.projects, path_id(team_id))
        return Response(status_code=204)

    @router.put("/teams/{team_id}/members", status_code=204, name="replaceTeamMembers")
    async def replace_team_members(
        team_id: str, body: Annotated[list[TeamMemberInput], Field(max_length=1000)], acting: acting_as
    ) -> Response:
        members = [(m.user_id, m.is_lead) for m in body]
        await asyncio.to_thread(
            projects.replace_team_members, org_of(acting), acting.actor, acting.projects, path_id(team_id), members
        )
        return Response(status_code=204)

    @router.get("/teams/{team_id}/members", name="listTeamMembers")
    async def list_team_members(
        team_id: str, acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.list_team_members, org_of(acting), acting.actor, acting.projects, path_id(team_id), limit, cursor
        )
        return found.body()

    # Service accounts -----------------------------------------------------------------------------------------

    @router.get("/service-accounts", name="listServiceAccounts")
    async def list_service_accounts(
        acting: acting_as, project_id: UUID | None = None, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.list_service_accounts, org_of(acting), acting.actor, acting.projects, project_id, limit, cursor
        )
        return found.body()

    @router.post("/service-accounts", status_code=201, name="createServiceAccount")
    async def create_service_account(
        body: ServiceAccountInput, acting: acting_as, response: Response
    ) -> dict[str, Any]:
        made = await asyncio.to_thread(
            projects.create_service_account,
            org_of(acting),
            acting.actor,
            acting.projects,
            body.project_id,
            body.name,
            body.owner_id,
            body.status,
        )
        return with_etag(made, response)

    @router.get("/service-accounts/{service_account_id}", name="getServiceAccount")
    async def get_service_account(service_account_id: str, acting: acting_as, response: Response) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.service_account, org_of(acting), acting.actor, acting.projects, path_id(service_account_id)
        )
        return with_etag(found, response)

    @router.patch("/service-accounts/{service_account_id}", name="changeServiceAccount")
    async def change_service_account(
        service_account_id: str,
        body: ServiceAccountChange,
        acting: acting_as,
        response: Response,
        if_match: IfMatch = None,
    ) -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True)
        found = await asyncio.to_thread(
            projects.change_service_account,
            org_of(acting),
            acting.actor,
            acting.projects,
            path_id(service_account_id),
            if_match,
            changes,
        )
        return with_etag(found, response)

    @router.delete("/service-accounts/{service_account_id}", status_code=204, name="removeServiceAccount")
    async def remove_service_account(service_account_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(
            projects.remove_service_account, org_of(acting), acting.actor, acting.projects, path_id(service_account_id)
        )
        return Response(status_code=204)

    # Workload identities --------------------------------------------------------------------------------------

    WORKLOADS = "/service-accounts/{service_account_id}/workload-identities"

    @router.get(WORKLOADS, name="listWorkloadIdentities")
    async def list_workload_identities(
        service_account_id: str, acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
    ) -> dict[str, Any]:
        found = await asyncio.to_thread(
            projects.list_workload_identities,
            org_of(acting),
            acting.actor,
            acting.projects,
            path_id(service_account_id),
            limit,
            cursor,
        )
        return found.body()

    @router.post(WORKLOADS, status_code=201, name="createWorkloadIdentity")
    async def create_workload_identity(
        service_account_id: str, body: WorkloadIdentityInput, acting: acting_as
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            projects.create_workload_identity,
            org_of(acting),
            acting.actor,
            acting.projects,
            path_id(service_account_id),
            body.issuer,
            body.subject,
            body.audience,
        )

    @router.delete(WORKLOADS + "/{workload_identity_id}", status_code=204, name="removeWorkloadIdentity")
    async def remove_workload_identity(
        service_account_id: str, workload_identity_id: str, acting: acting_as
    ) -> Response:
        await asyncio.to_thread(
            projects.remove_workload_identity,
            org_of(acting),
            acting.actor,
            acting.projects,
            path_id(service_account_id),
            path_id(workload_identity_id),
        )
        return Response(status_code=204)

    return router
