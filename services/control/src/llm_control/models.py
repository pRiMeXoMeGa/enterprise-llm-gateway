"""The model catalog, the models connected in each organization, what they can do, and their prices.

- The platform owner keeps the catalog of the region, chooses which models each organization may use, and sets
  public prices. An organization connects only models from its own list, through its own accounts.
- A model is connected (a deployment) through one account. It can be used only while it has an approved price, its
  place is approved for the region, and its account's address is one the region allows: preview for the projects
  given it, enabled for every project with a route to it. Nobody puts a retired model back into use.
- What a model can do is tested with small real calls (abilities.py). A provider answer that the model no longer
  exists retires the deployment at once, and the account's owner is told.
- Every price needs a second person. An approved price is never changed: a new one ends it where the new one starts,
  and no price starts before it is approved, so the cost of an earlier request never changes.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from llm_control.abilities import AbilityTests, Findings
from llm_control.accounts import Outgoing
from llm_control.database import (
    SYSTEM,
    Actor,
    Database,
    InUse,
    Overlaps,
    Period,
    Taken,
    Transaction,
    json_value,
    with_columns,
)
from llm_control.permissions import NOT_FOUND
from llm_control.providers import Providers
from llm_shared.cost import money_text
from llm_shared.errors import ApiError
from llm_shared.etag import etag_of, require_match
from llm_shared.pages import Page, cursor_id, decode_cursor, page
from llm_shared.provider_route import OPENAI_FORMATS, SPOKEN
from llm_shared.region import TRIAL_LOCATION, Region

log = logging.getLogger(__name__)

type Tell = Callable[[Outgoing], Awaitable[None]]


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


NO_ACCOUNT = _invalid("account_id", "There is no such account in this organization.")
NOT_THIS_MODEL = _invalid(
    "provider_model_name", "The name at the provider must be the name of the model in the catalog."
)
ABILITIES_PASSED = _invalid(
    "valid_during", "Abilities cannot start in the past: that would change what old requests meant."
)
MODEL_NOT_ALLOWED = _invalid("model_id", "This organization may not use this model. The platform owner chooses them.")
NO_MODEL = _invalid("model_id", "There is no such model in the catalog.")
OTHER_PROVIDER = _invalid("model_id", "This model comes from another provider than the account's.")
NOT_SPOKEN = _invalid("accepts_formats", "The account cannot speak one of these formats. Choose only ones it speaks.")
NOT_TESTABLE_YET = ApiError(
    409,
    "not_ready_yet",
    "Testing a model that speaks Anthropic's format comes in a later release. Its abilities come from the"
    " catalog until then.",
)
NO_PLACE = _invalid(
    "processing_location", "This place is not approved for the region. The platform owner approves places."
)
NO_PROVIDER = _invalid("provider_id", "There is no such provider.")
NEEDS_SPACE = _invalid("vector_space", "An embedding model needs its vector space.")
BAD_PERIOD = _invalid("valid_during", "The end must come after the start.")
START_PASSED = _invalid("valid_during", "A price cannot start in the past: that would change the cost of old requests.")
BAD_BASIS = _invalid("basis", "This kind of price is not possible here.")
TWICE = _invalid("lines", "Each unit may have one price for each step.")
PAST_END = _invalid("expires_at", "Choose an end in the future.")
UNKNOWN_MODELS = _invalid("model_ids", "Some of these models are not in the catalog.")
NOT_ALLOWED_HERE = ApiError(
    409, "not_allowed_here", "The region does not allow this account's address, so its models cannot be used."
)
ACCOUNT_OFF = ApiError(409, "account_off", "The account is switched off. Switch it on first.")
SECRET_OFF = ApiError(409, "secret_off", "The account's secret is switched off in the vault. Save a new one.")
NEEDS_PRICE = ApiError(409, "needs_price", "A model can be used only with an approved price.", param="status")
MODEL_RETIRED = ApiError(409, "model_retired", "The catalog says this model is retired.", param="status")
RETIRED = ApiError(409, "retired", "This model was withdrawn by its provider and stays retired.", param="status")
DEPLOYMENT_IN_USE = ApiError(409, "in_use", "Routes still send calls to this model. Change them first.")
MODELS_IN_USE = ApiError(
    409, "in_use", "A model you would take away is still connected or given to a project. Remove it there first."
)
ALREADY_ALLOWED = ApiError(409, "already_allowed", "This project may already use this model.")
CONNECTED = ApiError(
    409, "in_use", "A company has connected this model, so its provider, kind and name stay as they are."
)
ABILITIES_OVERLAP = ApiError(
    409, "abilities_overlap", "Abilities can only be recorded from after the start of the latest period."
)
SECOND_PERSON = ApiError(403, "second_person_needed", "Someone other than the person who proposed it must approve it.")
NOT_PROPOSED = ApiError(409, "not_proposed", "Only a proposed price can be approved.")
PRICE_OVERLAPS = ApiError(409, "price_overlaps", "Another approved price already covers part of this time.")


def _taken(what: str, field: str) -> ApiError:
    return ApiError(409, "name_taken", f"Another {what} already has this name.", param=field)


# In release 1 the Gateway answers chat and embeddings. Other kinds can be in the catalog, but not connected yet.
READY_KINDS = frozenset({"chat", "embedding"})
IN_USE = frozenset({"preview", "enabled"})
MODEL_KEYS = (
    "id",
    "provider_id",
    "name",
    "made_by",
    "is_open_weight",
    "kind",
    "lifecycle",
    "vector_space",
    "released_on",
    "retires_on",
    "first_seen_at",
    "last_seen_at",
)
CAPABILITY_KEYS = (
    "id",
    "model_id",
    "valid_during",
    "context_tokens",
    "max_output_tokens",
    "input_media",
    "supports_tools",
    "supports_streaming",
    "reasoning_levels",
    "extra",
    "source_url",
)
DEPLOYMENT_KEYS = (
    "organization_id",
    "id",
    "account_id",
    "model_id",
    "provider_model_name",
    "service_tier",
    "accepts_formats",
    "processing_location",
    "status",
    "approved_by",
    "approved_at",
)
# The deployment, and whether an approved price covers this moment. Row-level security shows only public prices and
# the organization's own contract prices.
DEPLOYMENT_QUERY = (
    "select d.*, exists (select from catalog.price_versions p where p.model_id = d.model_id"
    " and p.service_tier = d.service_tier and p.status = 'approved' and p.valid_during @> now()) as has_price"
    " from gateway.deployments d"
)
PRICE_KEYS = (
    "id",
    "model_id",
    "organization_id",
    "service_tier",
    "valid_during",
    "status",
    "basis",
    "source",
    "proposed_by",
    "approved_by",
    "approved_at",
)
# A place is approved when the platform owner added it, and "this computer" only while the copy is a trial.
PLACE_QUERY = "select * from ops.approved_locations where (not trial_only or ops.is_trial())"


def period(value: Period[datetime] | None) -> dict[str, Any] | None:
    """A period as the API shows it: from, and until, which is empty when it has no end."""
    if value is None:
        return None
    return {"from": value.lower, "until": value.upper}


def _record(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: period(row[k]) if k == "valid_during" else row[k] for k in keys}


def _with_etag(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "etag": etag_of(record)}


def _after_id(cursor: str | None) -> str | None:
    last = decode_cursor(cursor, 1)
    return cursor_id(last[0]) if last else None


def _lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {(line["unit"], line.get("from_input_tokens", 0)) for line in lines}
    if len(seen) != len(lines):
        raise TWICE
    return [{"from_input_tokens": 0, **line} for line in lines]


class Models:
    def __init__(
        self,
        db: Database,
        platform_db: Database,
        providers: Providers,
        abilities: AbilityTests,
        region: Region,
        tell: Tell,
    ) -> None:
        self._db, self._platform, self._providers = db, platform_db, providers
        self._abilities, self._region, self._tell = abilities, region, tell

    # The catalog --------------------------------------------------------------------------------------------------

    @staticmethod
    def _catalog_record(tx: Transaction, row: dict[str, Any]) -> dict[str, Any]:
        now = tx.row(
            "select * from catalog.model_capabilities where model_id = %s and valid_during @> now()", [row["id"]]
        )
        record = _with_etag(_record(row, MODEL_KEYS))
        return {**record, "capabilities": _record(now, CAPABILITY_KEYS) if now else None}

    def list_catalog_models(
        self,
        actor: Actor,
        search: str | None,
        kind: str | None,
        lifecycle: str | None,
        limit: int,
        cursor: str | None,
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.region_wide("catalog.read", actor) as tx:
            rows = tx.rows(
                "select * from catalog.models where (%(after)s::uuid is null or id > %(after)s::uuid)"
                " and (%(search)s::text is null or strpos(lower(name), lower(%(search)s)) > 0)"
                " and (%(kind)s::text is null or kind = %(kind)s) and (%(lc)s::text is null or lifecycle = %(lc)s)"
                " order by id limit %(limit)s",
                {"after": after, "search": search, "kind": kind, "lc": lifecycle, "limit": limit + 1},
            )
            found = page(rows, limit, lambda r: [str(r["id"])])
            return Page([self._catalog_record(tx, r) for r in found.items], found.next_cursor)

    def catalog_model(self, actor: Actor, model_id: UUID) -> dict[str, Any]:
        with self._db.region_wide("catalog.read", actor) as tx:
            row = tx.row("select * from catalog.models where id = %s", [model_id])
            if row is None:
                raise NOT_FOUND
            return self._catalog_record(tx, row)

    # The region's catalog, for the platform owner -------------------------------------------------------------------

    def list_region_providers(self, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._platform.region_wide("region.catalog", actor) as tx:
            rows = tx.rows(
                "select * from catalog.providers where (%s::uuid is null or id > %s::uuid) order by id limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_with_etag(dict(r)) for r in found.items], found.next_cursor)

    def create_provider(self, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        try:
            with self._platform.region_wide("region.catalog", actor, writable=True) as tx:
                row = tx.row(
                    "insert into catalog.providers (code, name, status_page_url) values (%s, %s, %s) returning *",
                    [fields["code"], fields["name"], fields.get("status_page_url")],
                )
                assert row is not None
                tx.audit("provider.create", "provider", row["id"], after=dict(row))
        except Taken:
            raise _taken("provider", "code") from None
        return _with_etag(dict(row))

    def change_provider(
        self, actor: Actor, provider_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            with self._platform.region_wide("region.catalog", actor, writable=True) as tx:
                old = tx.row("select * from catalog.providers where id = %s for update", [provider_id])
                if old is None:
                    raise NOT_FOUND
                require_match(if_match, dict(old))
                new = {**old, **changes}
                row = tx.row(
                    "update catalog.providers set code = %s, name = %s, status_page_url = %s where id = %s returning *",
                    [new["code"], new["name"], new["status_page_url"], provider_id],
                )
                assert row is not None
                tx.audit(
                    "provider.change",
                    "provider",
                    provider_id,
                    before={k: old[k] for k in changes},
                    after={k: row[k] for k in changes},
                )
        except Taken:
            raise _taken("provider", "code") from None
        return _with_etag(dict(row))

    def add_catalog_model(self, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        if fields["kind"] == "embedding" and not fields.get("vector_space"):
            raise NEEDS_SPACE
        columns = [k for k in MODEL_KEYS[1:10] if k in fields]
        try:
            with self._platform.region_wide("region.catalog", actor, writable=True) as tx:
                if tx.row("select from catalog.providers where id = %s", [fields["provider_id"]]) is None:
                    raise NO_PROVIDER
                # provider_id comes first in MODEL_KEYS[1:10] and is always given.
                row = tx.row(
                    with_columns(
                        "insert into catalog.models (provider_id{names}) values (%s{values}) returning *",
                        columns[1:],
                    ),
                    [fields[k] for k in columns],
                )
                assert row is not None
                record = self._catalog_record(tx, row)
                tx.audit("catalog_model.create", "model", row["id"], after=_record(row, MODEL_KEYS))
        except Taken:
            raise _taken("model of this provider", "name") from None
        return record

    def change_catalog_model(
        self, actor: Actor, model_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        with self._platform.region_wide("region.catalog", actor, writable=True) as tx:
            old = tx.row("select * from catalog.models where id = %s for update", [model_id])
            if old is None:
                raise NOT_FOUND
            require_match(if_match, _record(old, MODEL_KEYS))
            new = {**old, **changes}
            if new["kind"] == "embedding" and not new["vector_space"]:
                raise NEEDS_SPACE
            # A connected model is reached by its name, at its provider, as its kind: those stay while it is in use.
            moves = any(new[k] != old[k] for k in ("provider_id", "kind", "name"))
            if moves:
                found = tx.row("select catalog.model_is_connected(%s) as connected", [model_id])
                if found and found["connected"]:
                    raise CONNECTED
            row = tx.row(
                "update catalog.models set made_by = %(made_by)s, is_open_weight = %(is_open_weight)s,"
                " kind = %(kind)s, lifecycle = %(lifecycle)s, vector_space = %(vector_space)s,"
                " released_on = %(released_on)s, retires_on = %(retires_on)s, name = %(name)s,"
                " provider_id = %(provider_id)s where id = %(id)s returning *",
                new,
            )
            assert row is not None
            tx.audit(
                "catalog_model.change",
                "model",
                model_id,
                before={k: old[k] for k in changes},
                after={k: row[k] for k in changes},
            )
            return self._catalog_record(tx, row)

    def set_capabilities(self, actor: Actor, model_id: UUID, fields: dict[str, Any]) -> dict[str, Any]:
        """A new period of abilities from a date. The open period before it now ends where this one starts."""
        given = fields.pop("valid_during") or {}
        now = datetime.now(UTC)
        start = given.get("from") or now
        if start < now:
            raise ABILITIES_PASSED
        with self._platform.region_wide("region.catalog", actor, writable=True) as tx:
            if tx.row("select from catalog.models where id = %s for update", [model_id]) is None:
                raise NOT_FOUND
            latest = tx.row(
                "select id, lower(valid_during) as starts from catalog.model_capabilities where model_id = %s"
                " order by lower(valid_during) desc limit 1",
                [model_id],
            )
            if latest is not None:
                if latest["starts"] >= start:
                    raise ABILITIES_OVERLAP
                tx.execute(
                    "update catalog.model_capabilities set valid_during = tstzrange(lower(valid_during), %s)"
                    " where id = %s and (upper_inf(valid_during) or upper(valid_during) > %s)",
                    [start, latest["id"], start],
                )
            columns = [k for k in CAPABILITY_KEYS[3:] if k in fields and fields[k] is not None]
            fields = {**fields, "extra": json_value(fields.get("extra") or {})}
            row = tx.row(
                with_columns(
                    "insert into catalog.model_capabilities (model_id, valid_during{names})"
                    " values (%s, tstzrange(%s, null){values}) returning *",
                    columns,
                ),
                [model_id, start, *[fields[c] for c in columns]],
            )
            assert row is not None
            record = _record(row, CAPABILITY_KEYS)
            tx.audit("capabilities.set", "model", model_id, after=record)
        return record

    # Which models an organization may use ---------------------------------------------------------------------------

    def list_organization_models(self, actor: Actor, org: UUID, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._platform.region_wide("region.organization_models", actor) as tx:
            if tx.row("select from tenancy.organizations where id = %s", [org]) is None:
                raise NOT_FOUND
            rows = tx.rows(
                "select * from gateway.organization_models where organization_id = %s"
                " and (%s::uuid is null or model_id > %s::uuid) order by model_id limit %s",
                [org, after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["model_id"])])
        return Page([dict(r) for r in found.items], found.next_cursor)

    def replace_organization_models(self, actor: Actor, org: UUID, model_ids: list[UUID]) -> None:
        wanted = set(model_ids)
        try:
            with self._platform.region_wide("region.organization_models", actor, writable=True) as tx:
                if tx.row("select from tenancy.organizations where id = %s for update", [org]) is None:
                    raise NOT_FOUND
                known = {r["id"] for r in tx.rows("select id from catalog.models where id = any(%s)", [list(wanted)])}
                if known != wanted:
                    raise UNKNOWN_MODELS
                now = {
                    r["model_id"]
                    for r in tx.rows(
                        "select model_id from gateway.organization_models where organization_id = %s", [org]
                    )
                }
                if gone := now - wanted:
                    tx.execute(
                        "delete from gateway.organization_models where organization_id = %s and model_id = any(%s)",
                        [org, list(gone)],
                    )
                for model in sorted(wanted - now):
                    tx.execute(
                        "insert into gateway.organization_models (organization_id, model_id, granted_by)"
                        " values (%s, %s, %s)",
                        [org, model, actor.id],
                    )
                tx.audit(
                    "organization_models.replace",
                    "organization",
                    org,
                    before=sorted(str(m) for m in now),
                    after=sorted(str(m) for m in wanted),
                    organization_id=org,
                )
        except InUse:
            raise MODELS_IN_USE from None

    def list_allowed_models(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from gateway.organization_models where (%s::uuid is null or model_id > %s::uuid)"
                " order by model_id limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["model_id"])])
        return Page([dict(r) for r in found.items], found.next_cursor)

    def list_places(self, org: UUID, actor: Actor) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            rows = tx.rows(PLACE_QUERY + " order by code")
        return {"items": [dict(r) for r in rows], "next_cursor": None}

    # Models found in an account ---------------------------------------------------------------------------------------

    async def discover(self, org: UUID, actor: Actor, account_id: UUID) -> dict[str, Any]:
        """Compares what the account offers now with the catalog, the organization's list and what is connected."""
        link = await asyncio.to_thread(self._providers.connection, org, actor, account_id)
        self._usable(link)
        offered = await self._providers.calls.models(link.target, link.secret)
        if not isinstance(offered, list):
            raise ApiError(409, "provider_refused", offered.message)
        with self._db.read(org, actor) as tx:
            catalog = {
                r["name"]: r
                for r in tx.rows("select id, name, kind from catalog.models where provider_id = %s", [link.provider_id])
            }
            allowed = {r["model_id"] for r in tx.rows("select model_id from gateway.organization_models")}
            connected = {
                r["provider_model_name"]: r
                for r in tx.rows(
                    "select id, model_id, provider_model_name from gateway.deployments where account_id = %s",
                    [account_id],
                )
            }
        items = []
        for name in sorted(set(offered) | set(connected)):
            model = catalog.get(name)
            used = connected.get(name)
            if used is not None:
                state = "in_use" if name in offered else "missing"
            elif model is None:
                state = "new"
            elif model["kind"] not in READY_KINDS:
                state = "not_yet"
            else:
                state = "ready" if model["id"] in allowed else "not_allowed"
            model_id = used["model_id"] if used is not None else (model["id"] if model else None)
            kind = model["kind"] if model else None
            items.append(
                {
                    "name": name,
                    "state": state,
                    "model_id": model_id,
                    "kind": kind,
                    "deployment_id": used["id"] if used else None,
                }
            )
        return {"items": items}

    @staticmethod
    def _usable(link: Any) -> None:
        if not link.allowed_here:
            raise NOT_ALLOWED_HERE
        if not link.is_on:
            raise ACCOUNT_OFF
        if link.secret_off:
            raise SECRET_OFF

    # Connected models -------------------------------------------------------------------------------------------------

    @staticmethod
    def _deployment_record(row: dict[str, Any]) -> dict[str, Any]:
        return {**_with_etag({k: row[k] for k in DEPLOYMENT_KEYS}), "has_price": row["has_price"]}

    @staticmethod
    def _deployment(tx: Transaction, deployment_id: UUID, *, lock: bool = False) -> dict[str, Any]:
        if lock:
            tx.row("select from gateway.deployments where id = %s for update", [deployment_id])
        row = tx.row(DEPLOYMENT_QUERY + " where d.id = %s", [deployment_id])
        if row is None:
            raise NOT_FOUND
        return row

    def list_deployments(
        self, org: UUID, actor: Actor, account_id: UUID | None, status: str | None, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                DEPLOYMENT_QUERY + " where (%(after)s::uuid is null or d.id > %(after)s::uuid)"
                " and (%(account)s::uuid is null or d.account_id = %(account)s::uuid)"
                " and (%(status)s::text is null or d.status = %(status)s) order by d.id limit %(limit)s",
                {"after": after, "account": account_id, "status": status, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([self._deployment_record(r) for r in found.items], found.next_cursor)

    def deployment(self, org: UUID, actor: Actor, deployment_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._deployment_record(self._deployment(tx, deployment_id))

    def _check_deployment(self, tx: Transaction, new: dict[str, Any], link: Any, actor: Actor) -> None:
        """Everything a connected model needs, inside the region: refused otherwise."""
        model = tx.row("select provider_id, name, lifecycle from catalog.models where id = %s", [new["model_id"]])
        allowed = tx.row("select from gateway.organization_models where model_id = %s", [new["model_id"]])
        if model is None or allowed is None:
            raise MODEL_NOT_ALLOWED
        if model["provider_id"] != link.provider_id:
            raise OTHER_PROVIDER
        # Only the model the catalog names, so a call never goes to a model that was not allowed or priced.
        if new["provider_model_name"] != model["name"]:
            raise NOT_THIS_MODEL
        if not set(new["accepts_formats"]) <= SPOKEN.get(link.target.connection_type, frozenset()):
            raise NOT_SPOKEN  # a call, or an ability test, would go out in a format the account does not speak
        place = tx.row(PLACE_QUERY + " and code = %s", [new["processing_location"]])
        if place is None or (
            new["processing_location"] not in self._region.location_codes()
            and new["processing_location"] != TRIAL_LOCATION
        ):
            raise NO_PLACE
        if not link.allowed_here:
            raise NOT_ALLOWED_HERE
        if new["status"] in IN_USE:
            if model["lifecycle"] == "retired":
                raise MODEL_RETIRED
            priced = tx.row(
                "select from catalog.price_versions where model_id = %s and service_tier = %s and status = 'approved'"
                " and valid_during @> now()",
                [new["model_id"], new["service_tier"]],
            )
            if priced is None:
                raise NEEDS_PRICE
        if new["status"] == "enabled" and new.get("approved_by") is None:
            new["approved_by"], new["approved_at"] = actor.id, datetime.now(UTC)

    def create_deployment(self, org: UUID, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        try:
            link = self._providers.connection(org, actor, fields["account_id"])
        except ApiError as e:
            raise NO_ACCOUNT if e.status == 404 else e from None
        new = {"service_tier": "standard", "status": "waiting", "approved_by": None, "approved_at": None, **fields}
        try:
            with self._db.change(org, actor) as tx:
                self._check_deployment(tx, new, link, actor)
                row = tx.row(
                    "insert into gateway.deployments (organization_id, account_id, model_id, provider_model_name,"
                    " service_tier, accepts_formats, processing_location, status, approved_by, approved_at)"
                    " values (%(org)s, %(account_id)s, %(model_id)s, %(provider_model_name)s, %(service_tier)s,"
                    " %(accepts_formats)s, %(processing_location)s, %(status)s, %(approved_by)s, %(approved_at)s)"
                    " returning id",
                    {**new, "org": org},
                )
                assert row is not None
                record = self._deployment_record(self._deployment(tx, row["id"]))
                tx.audit("deployment.create", "deployment", row["id"], after={k: record[k] for k in DEPLOYMENT_KEYS})
        except Taken:
            raise _taken("connected model of this account", "provider_model_name") from None
        return record

    def change_deployment(
        self, org: UUID, actor: Actor, deployment_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        # The account never changes, so it is looked up before the change starts.
        link = self._providers.connection(org, actor, self.deployment(org, actor, deployment_id)["account_id"])
        try:
            with self._db.change(org, actor) as tx:
                row = self._deployment(tx, deployment_id, lock=True)
                before = self._deployment_record(row)
                require_match(if_match, {k: before[k] for k in DEPLOYMENT_KEYS})
                if row["status"] == "retired":
                    raise RETIRED
                new = {**{k: row[k] for k in DEPLOYMENT_KEYS}, **changes}
                if new["status"] != "enabled":
                    new["approved_by"], new["approved_at"] = None, None
                self._check_deployment(tx, new, link, actor)
                tx.execute(
                    "update gateway.deployments set provider_model_name = %(provider_model_name)s,"
                    " service_tier = %(service_tier)s, accepts_formats = %(accepts_formats)s,"
                    " processing_location = %(processing_location)s, status = %(status)s,"
                    " approved_by = %(approved_by)s, approved_at = %(approved_at)s where id = %(id)s",
                    {**new, "id": deployment_id},
                )
                after = self._deployment_record(self._deployment(tx, deployment_id))
                shown = sorted(set(changes) | {"status"})
                tx.audit(
                    "deployment.change",
                    "deployment",
                    deployment_id,
                    before={k: before[k] for k in shown},
                    after={k: after[k] for k in shown},
                )
        except Taken:
            raise _taken("connected model of this account", "provider_model_name") from None
        return after

    def remove_deployment(self, org: UUID, actor: Actor, deployment_id: UUID) -> None:
        try:
            with self._db.change(org, actor) as tx:
                row = self._deployment(tx, deployment_id, lock=True)
                tx.execute("delete from gateway.ability_tests where deployment_id = %s", [deployment_id])
                tx.execute("delete from gateway.deployments where id = %s", [deployment_id])
                tx.audit(
                    "deployment.remove",
                    "deployment",
                    deployment_id,
                    before={"provider_model_name": row["provider_model_name"], "status": row["status"]},
                )
        except InUse:
            raise DEPLOYMENT_IN_USE from None

    # What a model can do ----------------------------------------------------------------------------------------------

    def list_ability_tests(
        self, org: UUID, actor: Actor, deployment_id: UUID, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 2)
        with self._db.read(org, actor) as tx:
            self._deployment(tx, deployment_id)
            rows = tx.rows(
                "select * from gateway.ability_tests where deployment_id = %s"
                " and (%s::timestamptz is null or (tested_at, id) < (%s::timestamptz, %s::uuid))"
                " order by tested_at desc, id desc limit %s",
                [
                    deployment_id,
                    last[0] if last else None,
                    last[0] if last else None,
                    cursor_id(last[1]) if last else None,
                    limit + 1,
                ],
            )
        found = page(rows, limit, lambda r: [r["tested_at"].isoformat(), str(r["id"])])
        return Page([dict(r) for r in found.items], found.next_cursor)

    async def test_abilities(self, org: UUID, actor: Actor, deployment_id: UUID) -> dict[str, Any]:
        row, kind, link = await asyncio.to_thread(self._for_abilities, org, actor, deployment_id)
        findings = await self._abilities.run(link.target, link.secret, row["provider_model_name"], kind)
        saved, retired = await asyncio.to_thread(self._save_abilities, org, actor, deployment_id, findings)
        if retired:  # only the call that retired it tells the owner, so two tests at once send one mail
            await self._tell_owner(org, actor, link.owner_id, row["provider_model_name"], link.name)
        return saved

    def _for_abilities(self, org: UUID, actor: Actor, deployment_id: UUID) -> tuple[dict[str, Any], str, Any]:
        with self._db.read(org, actor) as tx:
            row = self._deployment(tx, deployment_id)
            model = tx.row("select kind from catalog.models where id = %s", [row["model_id"]])
        assert model is not None
        if row["status"] == "retired":
            raise RETIRED
        if not set(row["accepts_formats"]) <= OPENAI_FORMATS:  # the tests speak OpenAI's formats, for now
            raise NOT_TESTABLE_YET
        link = self._providers.connection(org, actor, row["account_id"])
        self._usable(link)
        return row, model["kind"], link

    def _save_abilities(
        self, org: UUID, actor: Actor, deployment_id: UUID, findings: Findings
    ) -> tuple[dict[str, Any], bool]:
        """The tests saved, and whether this call retired the model."""
        with self._db.change(org, actor) as tx:
            row = self._deployment(tx, deployment_id, lock=True)
            saved = [
                tx.row(
                    "insert into gateway.ability_tests (organization_id, deployment_id, ability, result, details,"
                    " measured_ms, started_by) values (%s, %s, %s, %s, %s, %s, %s) returning *",
                    [org, deployment_id, t.ability, t.result, json_value(t.details), t.measured_ms, actor.id],
                )
                for t in findings.tests
            ]
            tx.audit(
                "deployment.test_abilities",
                "deployment",
                deployment_id,
                after={t.ability: t.result for t in findings.tests},
            )
            retired = findings.withdrawn and row["status"] != "retired"
            if retired:
                tx.execute("update gateway.deployments set status = 'retired' where id = %s", [deployment_id])
                tx.audit(
                    "deployment.retire",
                    "deployment",
                    deployment_id,
                    before={"status": row["status"]},
                    after={"status": "retired"},
                    reason="The provider answered that the model no longer exists.",
                    actor=SYSTEM,
                )
        return {"items": [dict(r) for r in saved if r is not None]}, retired

    async def _tell_owner(self, org: UUID, actor: Actor, owner: UUID, model: str, account: str) -> None:
        def email() -> str | None:
            with self._db.read(org, actor) as tx:
                found = tx.row("select contact_email from identity.users where id = %s", [owner])
            return found["contact_email"] if found else None

        to = await asyncio.to_thread(email)
        if to:
            await self._tell(Outgoing("model_retired", to, details={"model": model, "account": account}))

    # Which projects may use a model -----------------------------------------------------------------------------------

    def list_project_models(
        self, org: UUID, actor: Actor, project_id: UUID, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            if tx.row("select from tenancy.projects where id = %s", [project_id]) is None:
                raise NOT_FOUND
            rows = tx.rows(
                "select * from gateway.project_models where project_id = %s"
                " and (%s::uuid is null or model_id > %s::uuid)"
                " order by model_id limit %s",
                [project_id, after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["model_id"])])
        return Page([dict(r) for r in found.items], found.next_cursor)

    def allow_project_model(self, org: UUID, actor: Actor, project_id: UUID, fields: dict[str, Any]) -> dict[str, Any]:
        ends = fields.get("expires_at")
        if ends is not None and ends <= datetime.now(UTC):
            raise PAST_END
        try:
            with self._db.change(org, actor) as tx:
                if tx.row("select from tenancy.projects where id = %s for update", [project_id]) is None:
                    raise NOT_FOUND
                if tx.row("select from gateway.organization_models where model_id = %s", [fields["model_id"]]) is None:
                    raise MODEL_NOT_ALLOWED
                row = tx.row(
                    "insert into gateway.project_models (organization_id, project_id, model_id, expires_at)"
                    " values (%s, %s, %s, %s) returning *",
                    [org, project_id, fields["model_id"], ends],
                )
                assert row is not None
                tx.audit(
                    "project_model.allow",
                    "project",
                    project_id,
                    after={"model_id": fields["model_id"], "expires_at": ends},
                )
        except Taken:
            raise ALREADY_ALLOWED from None
        return dict(row)

    def remove_project_model(self, org: UUID, actor: Actor, project_id: UUID, model_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            row = tx.row(
                "delete from gateway.project_models where project_id = %s and model_id = %s returning *",
                [project_id, model_id],
            )
            if row is None:
                raise NOT_FOUND
            tx.audit("project_model.remove", "project", project_id, before={"model_id": model_id})

    # Prices ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _price_record(tx: Transaction, row: dict[str, Any]) -> dict[str, Any]:
        lines = tx.rows(
            "select unit, from_input_tokens, usd_per_million from catalog.price_lines where price_version_id = %s"
            " order by from_input_tokens, unit",
            [row["id"]],
        )
        order = {u: i for i, u in enumerate(("input_token", "cached_input_token", "cache_write_token", "output_token"))}
        shown = sorted(lines, key=lambda line: (line["from_input_tokens"], order.get(line["unit"], 99), line["unit"]))
        return {
            **_record(row, PRICE_KEYS),
            "lines": [{**line, "usd_per_million": money_text(line["usd_per_million"])} for line in shown],
        }

    def list_prices(
        self,
        org: UUID,
        actor: Actor,
        model_id: UUID | None,
        status: str | None,
        on_date: datetime | None,
        limit: int,
        cursor: str | None,
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from catalog.price_versions where (%(after)s::uuid is null or id > %(after)s::uuid)"
                " and (%(model)s::uuid is null or model_id = %(model)s::uuid)"
                " and (%(status)s::text is null or status = %(status)s)"
                " and (%(on)s::timestamptz is null or valid_during @> %(on)s::timestamptz)"
                " order by id limit %(limit)s",
                {"after": after, "model": model_id, "status": status, "on": on_date, "limit": limit + 1},
            )
            found = page(rows, limit, lambda r: [str(r["id"])])
            return Page([self._price_record(tx, r) for r in found.items], found.next_cursor)

    @staticmethod
    def _propose(tx: Transaction, org: UUID | None, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        given = fields.get("valid_during") or {}
        now = datetime.now(UTC)
        start, until = given.get("from") or now, given.get("until")
        if given.get("from") is not None and start < now:
            raise START_PASSED
        if until is not None and until <= start:
            raise BAD_PERIOD
        row = tx.row(
            "insert into catalog.price_versions (model_id, organization_id, service_tier, valid_during, basis, source,"
            " proposed_by) values (%s, %s, %s, tstzrange(%s, %s), %s, %s, %s) returning *",
            [
                fields["model_id"],
                org,
                fields["service_tier"],
                start,
                until,
                fields["basis"],
                fields["source"],
                actor.id,
            ],
        )
        assert row is not None
        for line in _lines(fields["lines"]):
            tx.execute(
                "insert into catalog.price_lines (price_version_id, unit, from_input_tokens, usd_per_million)"
                " values (%s, %s, %s, %s)",
                [row["id"], line["unit"], line["from_input_tokens"], Decimal(line["usd_per_million"])],
            )
        record = Models._price_record(tx, row)
        tx.audit("price.propose", "price", row["id"], after=record)
        return record

    @staticmethod
    def _approve(tx: Transaction, actor: Actor, price_id: UUID, org: UUID | None) -> dict[str, Any]:
        row = tx.row(
            "select * from catalog.price_versions where id = %s and organization_id is not distinct from %s for update",
            [price_id, org],
        )
        if row is None:
            raise NOT_FOUND
        if row["status"] != "proposed":
            raise NOT_PROPOSED
        if row["proposed_by"] == actor.id:
            raise SECOND_PERSON
        # No price starts before it is approved, so no earlier request changes its cost.
        start = max(row["valid_during"].lower, datetime.now(UTC))
        until = row["valid_during"].upper
        if until is not None and until <= start:
            raise BAD_PERIOD
        # The price in force until now ends where this one starts.
        tx.execute(
            "update catalog.price_versions set valid_during = tstzrange(lower(valid_during), %s)"
            " where model_id = %s and organization_id is not distinct from %s and service_tier = %s"
            " and status = 'approved' and lower(valid_during) < %s"
            " and (upper_inf(valid_during) or upper(valid_during) > %s)",
            [start, row["model_id"], org, row["service_tier"], start, start],
        )
        done = tx.row(
            "update catalog.price_versions set status = 'approved', approved_by = %s, approved_at = now(),"
            " valid_during = tstzrange(%s, %s) where id = %s returning *",
            [actor.id, start, until, price_id],
        )
        assert done is not None
        record = Models._price_record(tx, done)
        tx.audit("price.approve", "price", price_id, before={"status": "proposed"}, after=record)
        return record

    def propose_contract_price(self, org: UUID, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        fields = {"basis": "contract_price", "service_tier": "standard", **fields}
        if fields["basis"] not in ("contract_price", "internal_rate"):
            raise BAD_BASIS
        with self._db.change(org, actor) as tx:
            if tx.row("select from gateway.organization_models where model_id = %s", [fields["model_id"]]) is None:
                raise MODEL_NOT_ALLOWED
            return self._propose(tx, org, actor, fields)

    def approve_contract_price(self, org: UUID, actor: Actor, price_id: UUID) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                return self._approve(tx, actor, price_id, org)
        except Overlaps:
            raise PRICE_OVERLAPS from None

    def propose_public_price(self, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        fields = {"basis": "provider_price", "service_tier": "standard", **fields}
        if fields["basis"] != "provider_price":
            raise BAD_BASIS
        with self._platform.region_wide("region.prices", actor, writable=True) as tx:
            if tx.row("select from catalog.models where id = %s", [fields["model_id"]]) is None:
                raise NO_MODEL
            return self._propose(tx, None, actor, fields)

    def approve_public_price(self, actor: Actor, price_id: UUID) -> dict[str, Any]:
        try:
            with self._platform.region_wide("region.prices", actor, writable=True) as tx:
                return self._approve(tx, actor, price_id, None)
        except Overlaps:
            raise PRICE_OVERLAPS from None
