"""The audit log of an organization, as the API file describes it: search, export as CSV, and check."""

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import AwareDatetime

from llm_control.audit_log import AuditLog, Search
from llm_control.operations import Acting, Guard
from llm_control.organizations_api import org_of
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit

Action = Annotated[str | None, Query(max_length=100)]


def audit_router(guard: Guard, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")
    acting_as = Annotated[Acting, Depends(guard)]

    @router.get("/audit-events", name="listAuditEvents", response_model=None)
    async def list_audit_events(
        acting: acting_as,
        since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
        until: AwareDatetime | None = None,
        actor_id: UUID | None = None,
        action: Action = None,
        resource_kind: Action = None,
        succeeded: bool | None = None,
        include_reads: bool = False,
        limit: Limit = DEFAULT_LIMIT,
        cursor: Cursor = None,
        accept: Annotated[str, Header(max_length=500)] = "application/json",
    ) -> dict[str, Any] | Response:
        search = Search(since, until, actor_id, action, resource_kind, succeeded, include_reads)
        if "text/csv" in accept:
            text, more = await asyncio.to_thread(audit.export, org_of(acting), acting.actor, search, cursor)
            headers = {"Content-Disposition": 'attachment; filename="audit-log.csv"'}
            if more is not None:
                headers["X-Next-Cursor"] = more  # the file holds part of what was found
            return Response(text, media_type="text/csv; charset=utf-8", headers=headers)
        found = await asyncio.to_thread(audit.search, org_of(acting), acting.actor, search, limit, cursor)
        return found.body()

    @router.post("/audit-events/verify", name="verifyAudit")
    async def verify_audit(acting: acting_as) -> dict[str, Any]:
        return await asyncio.to_thread(audit.verify, org_of(acting), acting.actor)

    return router
