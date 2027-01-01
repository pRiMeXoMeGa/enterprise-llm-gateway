"""Step 1.17: the published settings of an organization, and which version each Gateway copy uses."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path

from llm_control.operations import Acting, Guard
from llm_control.organizations_api import org_of
from llm_control.releases import Releases
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

Version = Annotated[int, Path(ge=1, lt=2**63)]


def releases_router(guard: Guard, releases: Releases) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    acting_as = Annotated[Acting, Depends(guard)]
    org = "/organizations/{organization_id}"

    @router.get(org + "/settings-releases", name="listReleases")
    async def list_releases(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(releases.list, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    @router.get(org + "/settings-releases/{version}", name="getRelease")
    async def get_release(version: Version, acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(releases.get, org_of(acting), acting.actor, version)

    @router.get(org + "/gateway-instances", name="listInstances")
    async def list_instances(acting: acting_as, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, Any]:
        found = await asyncio.to_thread(releases.instances, org_of(acting), acting.actor, limit, cursor)
        return found.body()

    return router
