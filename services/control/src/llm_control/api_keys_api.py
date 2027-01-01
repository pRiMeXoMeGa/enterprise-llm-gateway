"""API keys, as the API file describes them. The key itself is in the answer to createApiKey and rotateApiKey
only, and never again. Each route depends on the one Guard (operations.py); api_keys.py decides key by key."""

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import AwareDatetime, BaseModel, Field

from llm_control.api_keys import LONGEST_OVERLAP_HOURS, ApiKeys, Rights
from llm_control.auth_api import Name
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import org_of, path_id
from llm_control.permissions import Permissions
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

Address = Annotated[str, Field(min_length=1, max_length=50)]


class ApiKeyInput(BaseModel, extra="forbid"):
    project_id: UUID
    team_id: UUID | None = None
    service_account_id: UUID | None = None  # without it, the key belongs to the person who makes it
    name: Name
    allowed_ips: Annotated[list[Address], Field(max_length=100)] = []
    expires_at: AwareDatetime
    model_ids: Annotated[list[UUID], Field(max_length=200)] = []


class Rotation(BaseModel, extra="forbid"):
    overlap_hours: Annotated[int, Field(ge=1, le=LONGEST_OVERLAP_HOURS)]


def api_keys_router(guard: Guard, keys: ApiKeys, permissions: Permissions) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    acting_as = Annotated[Acting, Depends(guard)]

    async def rights_of(acting: Acting) -> Rights:
        org = org_of(acting)
        grants = await asyncio.to_thread(permissions.in_projects, acting.me.user_id, org)
        return Rights(acting.me.user_id, acting.permissions, {k: frozenset(v) for k, v in grants.items()})

    @router.get("/api-keys", name="listApiKeys")
    async def list_api_keys(
        acting: acting_as,
        project_id: UUID | None = None,
        team_id: UUID | None = None,
        user_id: UUID | None = None,
        expires_before: AwareDatetime | None = None,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        filters = {"project": project_id, "team": team_id, "user": user_id, "before": expires_before}
        found = await asyncio.to_thread(
            keys.list, org_of(acting), acting.actor, await rights_of(acting), filters, limit, cursor
        )
        return found.body()

    @router.post("/api-keys", status_code=201, name="createApiKey")
    async def create_api_key(body: ApiKeyInput, acting: acting_as) -> dict[str, Any]:
        key, record = await asyncio.to_thread(
            keys.create, org_of(acting), acting.actor, await rights_of(acting), body.model_dump()
        )
        return {"key": key, "record": record}

    @router.post("/api-keys/{api_key_id}/rotate", status_code=201, name="rotateApiKey")
    async def rotate_api_key(api_key_id: str, body: Rotation, acting: acting_as) -> dict[str, Any]:
        key, record = await asyncio.to_thread(
            keys.rotate, org_of(acting), acting.actor, await rights_of(acting), path_id(api_key_id), body.overlap_hours
        )
        return {"key": key, "record": record}

    @router.delete("/api-keys/{api_key_id}", status_code=204, name="revokeApiKey")
    async def revoke_api_key(api_key_id: str, acting: acting_as) -> Response:
        await asyncio.to_thread(keys.revoke, org_of(acting), acting.actor, await rights_of(acting), path_id(api_key_id))
        return Response(status_code=204)

    return router
