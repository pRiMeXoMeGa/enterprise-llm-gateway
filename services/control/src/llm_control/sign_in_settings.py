"""An organization's company sign-in: its Microsoft tenants, its email domains and its role links.

Everything runs with the admin website's login, one organization at a time, so row-level security never shows
another organization's rows. Every change is saved together with its audit entry.

- A tenant belongs to one organization in the whole region. It is approved only by someone who signs in with
  Microsoft from it, so its ID comes from Microsoft's checked answer and is never typed in (microsoft_api.py).
- Several organizations may add a domain, but it counts only once proved with its DNS record, and only one
  organization can prove it. Proving it removes the others' unproved claims. Then require_microsoft keeps
  password sign-in away from its addresses.
- Role links give only roles for the whole organization. Roles for one project, timed roles and the platform
  owner are never given by Microsoft.
"""

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, Taken, Transaction
from llm_control.domain_proof import DomainProof, normal_domain, record_name
from llm_control.permissions import ROLE_ABOVE_YOURS
from llm_shared.errors import ApiError
from llm_shared.etag import etag_of, require_match
from llm_shared.pages import Page, decode_cursor, page

LINKABLE_ROLES = frozenset({"organization_admin", "security_admin", "finance_admin", "analyst", "auditor"})

NOT_FOUND = ApiError(404, "not_found", "Nothing was found at this address.")
DOMAIN_TAKEN = ApiError(409, "domain_taken", "This domain is already added here.", param="domain")
DOMAIN_PROVED_ELSEWHERE = ApiError(
    409, "domain_taken", "Another organization here has already proved this domain.", param="domain"
)
TENANT_TAKEN = ApiError(409, "tenant_taken", "This Microsoft tenant is already added here.", param="tenant_id")
NOT_PROVED = ApiError(
    409,
    "dns_record_not_found",
    "The DNS record was not found yet. Add it at your domain provider, wait a few minutes, then try again.",
)


def _unknown_tenant(index: int) -> ApiError:
    field = f"[{index}].tenant_id"
    message = "Add this Microsoft tenant first."
    return ApiError(422, "tenant_not_added", message, param=field, fields={field: message})


def _role_not_linkable(index: int) -> ApiError:
    field = f"[{index}].role_code"
    message = "Only roles for the whole organization can come from Microsoft: " + ", ".join(sorted(LINKABLE_ROLES))
    return ApiError(422, "role_not_linkable", message, param=field, fields={field: message})


@dataclass(frozen=True)
class RoleLink:
    tenant_id: UUID
    entra_role: str
    role_code: str


def _with_etag(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "etag": etag_of(record)}


class SignInSettings:
    def __init__(self, db: Database, proof: DomainProof) -> None:
        self._db = db
        self._proof = proof

    # Domains ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _domain_record(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "organization_id": row["organization_id"],
            "domain": str(row["domain"]),
            "verified_at": row["verified_at"],
            "require_microsoft": row["require_microsoft"],
        }

    def _domain(self, row: dict[str, Any]) -> dict[str, Any]:
        record = self._domain_record(row)
        shown = _with_etag(record)
        shown["dns_record"] = {
            "type": "TXT",
            "name": record_name(record["domain"]),
            "value": self._proof.value(row["organization_id"], record["domain"]),
        }
        return shown

    def list_domains(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = str(last[0]) if last else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.organization_domains where (%s::text is null or domain > %s::citext)"
                " order by domain limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["domain"])])
        return Page([self._domain(r) for r in found.items], found.next_cursor)

    def create_domain(self, org: UUID, actor: Actor, domain: str, require_microsoft: bool) -> dict[str, Any]:
        domain = normal_domain(domain)
        try:
            with self._db.change(org, actor) as tx:
                row = tx.row(
                    "insert into tenancy.organization_domains (organization_id, domain, require_microsoft)"
                    " values (%s, %s, %s) returning *",
                    [org, domain, require_microsoft],
                )
                assert row is not None
                tx.audit("domain.create", "domain", domain, after={"require_microsoft": require_microsoft})
        except Taken:
            raise DOMAIN_TAKEN from None
        return self._domain(row)

    def _locked_domain(self, tx: Transaction, domain: str) -> dict[str, Any]:
        row = tx.row("select * from tenancy.organization_domains where domain = %s for update", [domain])
        if row is None:
            raise NOT_FOUND
        return row

    def change_domain(
        self, org: UUID, actor: Actor, domain: str, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        domain = normal_domain(domain)
        new_name = normal_domain(changes["domain"]) if "domain" in changes else None
        try:
            with self._db.change(org, actor) as tx:
                old = self._locked_domain(tx, domain)
                require_match(if_match, self._domain_record(old))
                name = new_name or domain
                row = tx.row(
                    "update tenancy.organization_domains set domain = %s, require_microsoft = %s,"
                    " verified_at = case when domain = %s::citext then verified_at end"
                    " where domain = %s returning *",
                    [name, changes.get("require_microsoft", old["require_microsoft"]), name, domain],
                )
                assert row is not None
                before = {"domain": domain, "require_microsoft": old["require_microsoft"]}
                tx.audit(
                    "domain.change",
                    "domain",
                    name,
                    before=before,
                    after={"domain": name, "require_microsoft": row["require_microsoft"]},
                )
        except Taken:
            raise DOMAIN_TAKEN from None
        return self._domain(row)

    async def verify_domain(self, org: UUID, actor: Actor, domain: str) -> dict[str, Any]:
        domain = normal_domain(domain)
        if not await asyncio.to_thread(self._exists, org, actor, domain):
            raise NOT_FOUND
        if not await self._proof.proved(org, domain):
            raise NOT_PROVED
        return await asyncio.to_thread(self._mark_proved, org, actor, domain)

    def _exists(self, org: UUID, actor: Actor, domain: str) -> bool:
        with self._db.read(org, actor) as tx:
            return tx.row("select 1 from tenancy.organization_domains where domain = %s", [domain]) is not None

    def _mark_proved(self, org: UUID, actor: Actor, domain: str) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                self._locked_domain(tx, domain)
                row = tx.row(
                    "update tenancy.organization_domains set verified_at = coalesce(verified_at, now())"
                    " where domain = %s returning *",
                    [domain],
                )
                assert row is not None
                # Each removed claim leaves an entry in the log of the organization that had it.
                removed = tx.row("select tenancy.remove_unproved_claims(%s) as n", [domain])
                after = {"verified_at": row["verified_at"], "other_claims_removed": removed["n"] if removed else 0}
                tx.audit("domain.verify", "domain", domain, after=after)
        except Taken:
            raise DOMAIN_PROVED_ELSEWHERE from None
        return self._domain(row)

    def remove_domain(self, org: UUID, actor: Actor, domain: str) -> None:
        domain = normal_domain(domain)
        with self._db.change(org, actor) as tx:
            old = self._locked_domain(tx, domain)
            tx.execute("delete from tenancy.organization_domains where domain = %s", [domain])
            tx.audit("domain.remove", "domain", domain, before={"require_microsoft": old["require_microsoft"]})

    # Microsoft tenants ---------------------------------------------------------------------------------------

    @staticmethod
    def _tenant_record(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "organization_id": row["organization_id"],
            "tenant_id": row["tenant_id"],
            "create_users_on_first_sign_in": row["create_users_on_first_sign_in"],
            "approved_by": row["approved_by"],
            "approved_at": row["approved_at"],
        }

    def _tenant(self, row: dict[str, Any]) -> dict[str, Any]:
        return _with_etag(self._tenant_record(row))

    def list_tenants(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = str(last[0]) if last else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.microsoft_tenants where (%s::uuid is null or tenant_id > %s::uuid)"
                " order by tenant_id limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["tenant_id"])])
        return Page([self._tenant(r) for r in found.items], found.next_cursor)

    def create_tenant(self, org: UUID, actor: Actor, tenant_id: UUID, create_users: bool) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                row = tx.row(
                    "insert into tenancy.microsoft_tenants"
                    " (organization_id, tenant_id, create_users_on_first_sign_in, approved_by, approved_at)"
                    " values (%s, %s, %s, %s, now()) returning *",
                    [org, tenant_id, create_users, actor.id],
                )
                assert row is not None
                tx.audit(
                    "microsoft_tenant.create",
                    "microsoft_tenant",
                    tenant_id,
                    after={"create_users_on_first_sign_in": create_users},
                )
        except Taken:
            raise TENANT_TAKEN from None
        return self._tenant(row)

    def _locked_tenant(self, tx: Transaction, tenant_id: UUID) -> dict[str, Any]:
        row = tx.row("select * from tenancy.microsoft_tenants where tenant_id = %s for update", [tenant_id])
        if row is None:
            raise NOT_FOUND
        return row

    def change_tenant(
        self, org: UUID, actor: Actor, tenant_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        """Only whether people are created at their first sign-in. The ID itself comes from Microsoft, so it never
        changes by hand: another tenant is approved by signing in from it."""
        with self._db.change(org, actor) as tx:
            old = self._locked_tenant(tx, tenant_id)
            require_match(if_match, self._tenant_record(old))
            create_users = changes.get("create_users_on_first_sign_in", old["create_users_on_first_sign_in"])
            row = tx.row(
                "update tenancy.microsoft_tenants set create_users_on_first_sign_in = %s where tenant_id = %s"
                " returning *",
                [create_users, tenant_id],
            )
            assert row is not None
            tx.audit(
                "microsoft_tenant.change",
                "microsoft_tenant",
                tenant_id,
                before={"create_users_on_first_sign_in": old["create_users_on_first_sign_in"]},
                after={"create_users_on_first_sign_in": create_users},
            )
        return self._tenant(row)

    def remove_tenant(self, org: UUID, actor: Actor, tenant_id: UUID) -> None:
        """Its role links go with it. People of the tenant keep their accounts but cannot sign in with Microsoft."""
        with self._db.change(org, actor) as tx:
            self._locked_tenant(tx, tenant_id)
            links = tx.execute("delete from tenancy.microsoft_role_mappings where tenant_id = %s", [tenant_id])
            tx.execute("delete from tenancy.microsoft_tenants where tenant_id = %s", [tenant_id])
            tx.audit("microsoft_tenant.remove", "microsoft_tenant", tenant_id, before={"role_links": links})

    # Role links ------------------------------------------------------------------------------------------------

    def list_roles(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 3)
        key = [str(v) if v is not None else None for v in last] if last else [None, None, None]
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select organization_id, tenant_id, entra_role, role_code from tenancy.microsoft_role_mappings"
                " where %s::uuid is null or (tenant_id, entra_role, role_code) > (%s::uuid, %s, %s)"
                " order by tenant_id, entra_role, role_code limit %s",
                [key[0], key[0], key[1], key[2], limit + 1],
            )
        return page(rows, limit, lambda r: [str(r["tenant_id"]), r["entra_role"], r["role_code"]])

    def replace_roles(self, org: UUID, actor: Actor, links: list[RoleLink], rights: frozenset[str]) -> None:
        """rights: what the person who sets the links may do. A link gives no role with more rights than that."""
        for i, link in enumerate(links):
            if link.role_code not in LINKABLE_ROLES:
                raise _role_not_linkable(i)
        wanted = sorted({(str(x.tenant_id), x.entra_role, x.role_code) for x in links})
        with self._db.change(org, actor) as tx:
            given = sorted({x.role_code for x in links})
            needed = {
                r["permission"]
                for r in tx.rows("select permission from tenancy.role_permissions where role_code = any(%s)", [given])
            }
            if not needed <= rights:
                raise ROLE_ABOVE_YOURS
            tenants = {r["tenant_id"] for r in tx.rows("select tenant_id from tenancy.microsoft_tenants for share")}
            for i, link in enumerate(links):
                if link.tenant_id not in tenants:
                    raise _unknown_tenant(i)
            before = tx.rows(
                "select tenant_id, entra_role, role_code from tenancy.microsoft_role_mappings"
                " order by tenant_id, entra_role, role_code for update"
            )
            tx.execute("delete from tenancy.microsoft_role_mappings")
            for tenant_id, entra_role, role_code in wanted:
                tx.execute(
                    "insert into tenancy.microsoft_role_mappings (organization_id, tenant_id, entra_role, role_code)"
                    " values (%s, %s, %s, %s)",
                    [org, tenant_id, entra_role, role_code],
                )
            tx.audit(
                "microsoft_roles.replace",
                "organization",
                org,
                before=before,
                after=[{"tenant_id": t, "entra_role": e, "role_code": r} for t, e, r in wanted],
            )
