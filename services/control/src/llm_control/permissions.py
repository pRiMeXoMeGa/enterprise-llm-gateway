"""What a signed-in person may do in one organization, from their roles.

- A platform owner may do everything a platform owner's role gives, in every organization of the region.
- Anyone else must be an active member of an active organization. Their permissions are those of the roles they
  hold for the whole organization, without the ones that ran out. A role for one project counts only there:
  in_projects gives those, and only the operations of projects, teams and service accounts use them.

Someone who is not a member gets 404, the same as for an organization that does not exist, so nobody learns
which organizations are there. A member without the permission gets 403.
"""

import asyncio
from dataclasses import dataclass
from uuid import UUID

from llm_control.access import SignedIn
from llm_control.database import Actor, Database
from llm_shared.errors import ApiError

NOT_FOUND = ApiError(404, "not_found", "Nothing was found at this address.")
ROLE_ABOVE_YOURS = ApiError(
    403, "role_above_yours", "You cannot give a role with more rights than your own.", param="role_code"
)
NOT_ALLOWED = ApiError(403, "not_allowed", "You do not have permission to do this here. Ask your administrator.")


@dataclass(frozen=True)
class Allowed:
    """A person checked for one permission in one organization."""

    organization_id: UUID
    user_id: UUID
    session_id: UUID


class Permissions:
    def __init__(self, db: Database) -> None:
        self._db = db  # the sign-in login: it sees platform owners, members and roles across the region

    def is_platform_owner(self, user_id: UUID) -> bool:
        with self._db.region_wide("access.permissions", Actor("user", user_id)) as tx:
            found = tx.row(
                "select exists (select from identity.platform_owners where user_id = %s) as owner", [user_id]
            )
        return bool(found and found["owner"])

    def of(self, user_id: UUID, organization_id: UUID) -> frozenset[str] | None:
        """None when the person may not see the organization at all."""
        with self._db.region_wide("access.permissions", Actor("user", user_id)) as tx:
            owner = tx.row(
                "select exists (select from identity.platform_owners where user_id = %s) as owner,"
                " exists (select from tenancy.organizations where id = %s) as found",
                [user_id, organization_id],
            )
            assert owner is not None
            if not owner["found"]:
                return None
            if owner["owner"]:
                rows = tx.rows("select permission from tenancy.role_permissions where role_code = 'platform_owner'")
                return frozenset(r["permission"] for r in rows)
            member = tx.row(
                "select 1 from tenancy.organization_members m join tenancy.organizations g on g.id = m.organization_id"
                " where m.organization_id = %s and m.user_id = %s and m.status = 'active' and g.status = 'active'",
                [organization_id, user_id],
            )
            if member is None:
                return None
            rows = tx.rows(
                "select distinct p.permission from tenancy.role_assignments r"
                " join tenancy.role_permissions p on p.role_code = r.role_code"
                " where r.organization_id = %s and r.user_id = %s and r.project_id is null"
                " and (r.expires_at is null or r.expires_at > now())",
                [organization_id, user_id],
            )
            return frozenset(r["permission"] for r in rows)

    def in_projects(self, user_id: UUID, organization_id: UUID) -> dict[str, frozenset[UUID]]:
        """For each permission, the projects where a project role gives it: only for an active member of an active
        organization, and without the roles that ran out."""
        with self._db.region_wide("access.permissions", Actor("user", user_id)) as tx:
            rows = tx.rows(
                "select p.permission, r.project_id from tenancy.role_assignments r"
                " join tenancy.role_permissions p on p.role_code = r.role_code"
                " join tenancy.organization_members m"
                " on m.organization_id = r.organization_id and m.user_id = r.user_id"
                " join tenancy.organizations g on g.id = r.organization_id"
                " where r.organization_id = %s and r.user_id = %s and r.project_id is not null"
                " and (r.expires_at is null or r.expires_at > now()) and m.status = 'active' and g.status = 'active'",
                [organization_id, user_id],
            )
        found: dict[str, set[UUID]] = {}
        for r in rows:
            found.setdefault(r["permission"], set()).add(r["project_id"])
        return {k: frozenset(v) for k, v in found.items()}

    async def check(self, me: SignedIn, organization_id: UUID, permission: str) -> Allowed:
        found = await asyncio.to_thread(self.of, me.user_id, organization_id)
        if found is None:
            raise NOT_FOUND
        if permission not in found:
            raise NOT_ALLOWED
        return Allowed(organization_id, me.user_id, me.session_id)
