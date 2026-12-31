"""Platform owner work on the whole region: organizations, their totals, and the approved locations.

It runs with the platform login, and every change is saved with its audit entry, in the log of the organization
it changes. A platform owner sees totals of each organization, never single requests, prompts or replies.

- An organization is created together with its first monthly budget, its models and the invitation of its first
  administrator, in one step: all of it or nothing. Platform work waits until the first setup is finished.
- Suspending an organization takes effect at once: the permission check refuses its people, and Microsoft
  sign-in refuses its tenants. Stopping its calls comes with the Gateway's published settings (step 1.17).
- An approved location must be in the region file, which is the outer limit. Its words come from the file.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, InUse, Taken, Transaction
from llm_control.invitations import invite
from llm_control.permissions import NOT_FOUND
from llm_shared.errors import ApiError
from llm_shared.pages import Page, decode_cursor, page
from llm_shared.region import Region

SETUP_NOT_FINISHED = ApiError(
    409,
    "setup_not_finished",
    "Finish the first setup before this: a platform owner with a second step, and an emergency account.",
)
SLUG_TAKEN = ApiError(409, "slug_taken", "Another organization here already uses this short name.", param="slug")
NOT_IN_REGION_FILE = ApiError(
    422,
    "location_not_in_region_file",
    "Only a location from the region file can be approved. Add it there first, if models really process"
    " requests inside the region.",
    param="code",
)
LOCATION_ADDED = ApiError(409, "location_added", "This location is already approved.", param="code")
LOCATION_IN_USE = ApiError(409, "location_in_use", "A deployment uses this location. Move it first.", param="code")


def unknown_models(ids: list[UUID]) -> ApiError:
    message = "These models are not in the catalog: " + ", ".join(str(i) for i in ids)
    return ApiError(422, "model_not_found", message, param="model_ids", fields={"model_ids": message})


@dataclass(frozen=True)
class NewOrganization:
    name: str
    slug: str
    first_admin_email: str
    monthly_budget_usd: Decimal | None
    model_ids: list[UUID]


def decimal_text(amount: Decimal) -> str:
    """Money as plain decimal text, never with an exponent such as 0E-10."""
    return format(amount, "f")


@dataclass(frozen=True)
class Created:
    organization: dict[str, Any]
    invitation_token: str  # for the mail to the first administrator


def organization_record(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": str(row["slug"]),
        "status": row["status"],
        "display_currency": row["display_currency"].strip(),
        "time_zone": row["time_zone"],
        "default_language": row["default_language"],
        "usage_retention_months": row["usage_retention_months"],
        "allow_email_sign_in": row["allow_email_sign_in"],
        "require_second_factor": row["require_second_factor"],
        "created_at": row["created_at"],
    }


def _location(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("code", "description", "checked_at", "source_url", "trial_only")}


class Organizations:
    def __init__(self, db: Database, region: Region) -> None:
        self._db = db  # the platform login
        self._region = region

    # Organizations ----------------------------------------------------------------------------------------------

    def list_organizations(self, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = str(last[0]) if last else None
        with self._db.region_wide("region.organizations", actor) as tx:
            rows = tx.rows(
                "select * from tenancy.organizations where (%s::citext is null or slug > %s::citext)"
                " order by slug limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["slug"])])
        return Page([organization_record(r) for r in found.items], found.next_cursor)

    def create(self, actor: Actor, new: NewOrganization, setup_finished: bool) -> Created:
        if not setup_finished:
            raise SETUP_NOT_FINISHED
        assert actor.id is not None
        try:
            with self._db.region_wide("region.organizations", actor, writable=True) as tx:
                row = tx.row(
                    "insert into tenancy.organizations (name, slug, time_zone) values (%s, %s, %s) returning *",
                    [new.name, new.slug, self._region.time_zone],
                )
                assert row is not None
                org: UUID = row["id"]
                if new.monthly_budget_usd is not None:
                    tx.execute(
                        "insert into gateway.budgets (organization_id, period, time_zone, amount_usd)"
                        " values (%s, 'month', %s, %s)",
                        [org, self._region.time_zone, new.monthly_budget_usd],
                    )
                self._add_models(tx, org, actor.id, new.model_ids)
                invitation, token = invite(
                    tx, org, new.first_admin_email, "organization_admin", actor.id, replace=False
                )
                tx.audit(
                    "organization.create",
                    "organization",
                    org,
                    after={
                        **organization_record(row),
                        "monthly_budget_usd": new.monthly_budget_usd,
                        "model_ids": new.model_ids,
                        "first_admin_invitation_id": invitation["id"],
                    },
                    organization_id=org,
                )
        except Taken:
            raise SLUG_TAKEN from None
        return Created(organization_record(row), token)

    @staticmethod
    def _add_models(tx: Transaction, org: UUID, actor_id: UUID, model_ids: list[UUID]) -> None:
        if not model_ids:
            return
        known = {r["id"] for r in tx.rows("select id from catalog.models where id = any(%s)", [model_ids])}
        if missing := [m for m in model_ids if m not in known]:
            raise unknown_models(missing)
        for model in dict.fromkeys(model_ids):
            tx.execute(
                "insert into gateway.organization_models (organization_id, model_id, granted_by) values (%s, %s, %s)",
                [org, model, actor_id],
            )

    def suspend(self, actor: Actor, organization_id: UUID, reason: str) -> dict[str, Any]:
        with self._db.region_wide("region.organizations", actor, writable=True) as tx:
            old = tx.row("select * from tenancy.organizations where id = %s for update", [organization_id])
            if old is None:
                raise NOT_FOUND
            row = tx.row(
                "update tenancy.organizations set status = 'suspended' where id = %s returning *", [organization_id]
            )
            assert row is not None
            tx.audit(
                "organization.suspend",
                "organization",
                organization_id,
                before={"status": old["status"]},
                after={"status": "suspended"},
                reason=reason,
                organization_id=organization_id,
            )
        return organization_record(row)

    def restore(self, actor: Actor, organization_id: UUID, reason: str) -> dict[str, Any]:
        """Brings back a suspended organization. Its people get back the access they had."""
        with self._db.region_wide("region.organizations", actor, writable=True) as tx:
            old = tx.row("select * from tenancy.organizations where id = %s for update", [organization_id])
            if old is None:
                raise NOT_FOUND
            if old["status"] != "suspended":
                raise ApiError(409, "not_suspended", "This organization is not suspended.")
            row = tx.row(
                "update tenancy.organizations set status = 'active' where id = %s returning *", [organization_id]
            )
            assert row is not None
            tx.audit(
                "organization.restore",
                "organization",
                organization_id,
                before={"status": "suspended"},
                after={"status": "active"},
                reason=reason,
                organization_id=organization_id,
            )
        return organization_record(row)

    def emergency_accounts(self, actor: Actor) -> list[dict[str, Any]]:
        """Name, last use and second step only, through the one database function that may show them."""
        with self._db.region_wide("region.organizations", actor) as tx:
            return tx.rows("select * from ops.emergency_accounts()")

    def totals(self, actor: Actor, since: datetime, until: datetime) -> list[dict[str, Any]]:
        """Totals only, through the one database function that may count them."""
        with self._db.region_wide("region.organizations", actor) as tx:
            rows = tx.rows("select * from ops.organization_totals(%s, %s) order by organization_id", [since, until])
        return [
            {
                "organization_id": r["organization_id"],
                "people": r["people"],
                "requests": r["requests"],
                "requests_without_price": r["requests_without_price"],
                "cost_usd": decimal_text(r["cost_usd"]),
                "monthly_budget_usd": None
                if r["monthly_budget_usd"] is None
                else decimal_text(r["monthly_budget_usd"]),
            }
            for r in rows
        ]

    # Approved locations -----------------------------------------------------------------------------------------

    def list_locations(self, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = str(last[0]) if last else None
        with self._db.region_wide("region.locations", actor) as tx:
            rows = tx.rows(
                "select * from ops.approved_locations where (%s::text is null or code > %s) order by code limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [r["code"]])
        return Page([_location(r) for r in found.items], found.next_cursor)

    def create_location(self, actor: Actor, code: str) -> dict[str, Any]:
        listed = next((loc for loc in self._region.approved_locations if loc.code == code), None)
        if listed is None:
            raise NOT_IN_REGION_FILE
        try:
            with self._db.region_wide("region.locations", actor, writable=True) as tx:
                row = tx.row(
                    "insert into ops.approved_locations (code, description, checked_at, source_url)"
                    " values (%s, %s, %s, %s) returning *",
                    [listed.code, listed.description, listed.checked_at, str(listed.source_url)],
                )
                assert row is not None
                tx.audit("location.create", "location", code, after=_location(row))
        except Taken:
            raise LOCATION_ADDED from None
        return _location(row)

    def remove_location(self, actor: Actor, code: str) -> None:
        try:
            with self._db.region_wide("region.locations", actor, writable=True) as tx:
                old = tx.row("delete from ops.approved_locations where code = %s returning *", [code])
                if old is None:
                    raise NOT_FOUND
                tx.audit("location.remove", "location", code, before=_location(old))
        except InUse:
            raise LOCATION_IN_USE from None
