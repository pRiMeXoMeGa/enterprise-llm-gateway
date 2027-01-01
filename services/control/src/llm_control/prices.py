"""Prices over time: the calculator, declining a proposal, price files, exchange rates and hosting costs.

Proposing and approving a price are in models.py, since step 1.15. An imported file only proposes prices: a second
person still approves each one. Costs are exact US dollars; an exchange rate only changes how an amount is shown.
"""

import csv
import io
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, Overlaps, Taken, Transaction
from llm_control.models import NOT_PROPOSED, Models
from llm_control.permissions import NOT_FOUND
from llm_control.spreadsheet import csv_text
from llm_shared.cost import Line, cost_of, in_currency, money_text
from llm_shared.errors import ApiError
from llm_shared.pages import Page, cursor_id, cursor_time, decode_cursor, page


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


NO_PRICE = ApiError(409, "no_price", "This model has no approved price at that moment, so its cost is not known.")
RATE_ADDED = ApiError(409, "rate_added", "This currency already has a rate for this day.", param="rate_date")
COST_ADDED = ApiError(
    409, "cost_added", "This model already has a hosting cost for part of this time.", param="starts_at"
)
NOT_HOSTED = _invalid("deployment_id", "Only a connected model on our own servers has a hosting cost.")
BAD_TIMES = _invalid("ends_at", "The end must come after the start.")
TOO_MANY_LINES = 2000
MOST_EXPORTED = 10_000

FILE_COLUMNS = (
    "provider",
    "model",
    "service_tier",
    "basis",
    "status",
    "from",
    "until",
    "unit",
    "from_input_tokens",
    "usd_per_million",
    "source",
)
IMPORT_NEEDS = ("provider", "model", "unit", "usd_per_million", "source")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
UNITS = (
    "input_token",
    "cached_input_token",
    "cache_write_token",
    "output_token",
    "reasoning_token",
    "audio_input_token",
    "audio_output_token",
    "image_input_token",
    "audio_minute",
    "character",
    "image",
    "search",
    "hour",
)

# The price in force for a model at a moment: the organization's own contract price first, then the public price.
PRICE_AT = (
    "select * from catalog.price_versions where model_id = %s and service_tier = %s and status = 'approved'"
    " and valid_during @> %s::timestamptz order by organization_id nulls last limit 1"
)


def _plain(value: Decimal) -> str:
    """A decimal without an exponent, such as 6000000 rather than 6E+6."""
    return format(value, "f") if value != value.to_integral_value() else format(value.quantize(Decimal(1)), "f")


def _line_error(number: int, message: str) -> ApiError:
    field = f"line {number}"
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


class Prices:
    def __init__(self, db: Database, platform_db: Database) -> None:
        self._db = db  # the admin website's login, one organization at a time
        self._platform = platform_db  # the platform owner's login, for the region's exchange rates

    # The calculator ---------------------------------------------------------------------------------------------

    def estimate(
        self,
        org: UUID,
        actor: Actor,
        model_id: UUID,
        service_tier: str,
        quantities: dict[str, Decimal],
        requests: int,
        at: datetime | None,
    ) -> dict[str, Any]:
        moment = at or datetime.now(UTC)
        with self._db.read(org, actor) as tx:
            price = tx.row(PRICE_AT, [model_id, service_tier, moment])
            if price is None:
                raise NO_PRICE
            lines = tx.rows(
                "select unit, from_input_tokens, usd_per_million from catalog.price_lines where price_version_id = %s",
                [price["id"]],
            )
            currency = tx.row("select display_currency from tenancy.organizations where id = %s", [org])
            shown = currency["display_currency"] if currency else "USD"
            rate = None
            if shown != "USD":
                rate = tx.row(
                    "select units_per_usd, rate_date from catalog.exchange_rates where currency = %s"
                    " and rate_date <= %s order by rate_date desc limit 1",
                    [shown, moment.date()],
                )
        found = cost_of(
            [Line(x["unit"], x["from_input_tokens"], x["usd_per_million"]) for x in lines], quantities, requests
        )
        total = found.total_usd
        return {
            "price_id": price["id"],
            "basis": price["basis"],
            "at": moment,
            "lines": [
                {
                    "unit": c.unit,
                    "quantity": _plain(c.quantity),
                    "from_input_tokens": c.from_input_tokens,
                    "usd_per_million": money_text(c.usd_per_million),
                    "cost_usd": money_text(c.cost_usd),
                }
                for c in found.lines
            ],
            "unpriced_units": found.unpriced,
            "total_usd": None if total is None else money_text(total),
            "per_request_usd": None if found.per_request_usd is None else money_text(found.per_request_usd),
            "currency": shown,
            "display_total": None
            if rate is None or total is None
            else money_text(in_currency(total, rate["units_per_usd"])),
            "rate_date": None if rate is None else rate["rate_date"],
        }

    # Declining a proposal -----------------------------------------------------------------------------------------

    @staticmethod
    def _decline(tx: Transaction, price_id: UUID, org: UUID | None, reason: str) -> dict[str, Any]:
        row = tx.row(
            "select * from catalog.price_versions where id = %s and organization_id is not distinct from %s for update",
            [price_id, org],
        )
        if row is None:
            raise NOT_FOUND
        if row["status"] != "proposed":
            raise NOT_PROPOSED
        done = tx.row("update catalog.price_versions set status = 'rejected' where id = %s returning *", [price_id])
        assert done is not None
        record = Models._price_record(tx, done)
        tx.audit("price.decline", "price", price_id, before={"status": "proposed"}, after=record, reason=reason)
        return record

    def decline_contract_price(self, org: UUID, actor: Actor, price_id: UUID, reason: str) -> dict[str, Any]:
        with self._db.change(org, actor) as tx:
            return self._decline(tx, price_id, org, reason)

    def decline_public_price(self, actor: Actor, price_id: UUID, reason: str) -> dict[str, Any]:
        with self._platform.region_wide("region.prices", actor, writable=True) as tx:
            return self._decline(tx, price_id, None, reason)

    # Price files --------------------------------------------------------------------------------------------------

    def export(
        self, org: UUID, actor: Actor, model_id: UUID | None, status: str | None, on_date: datetime | None = None
    ) -> str:
        """Every price this organization sees, one row for each line, as a spreadsheet file. Saved as a read."""
        with self._db.change(org, actor) as tx:
            rows = tx.rows(
                "select p.code as provider, m.name as model, v.service_tier, v.basis, v.status,"
                " lower(v.valid_during) as starts, upper(v.valid_during) as ends, l.unit, l.from_input_tokens,"
                " l.usd_per_million, v.source from catalog.price_versions v"
                " join catalog.models m on m.id = v.model_id join catalog.providers p on p.id = m.provider_id"
                " join catalog.price_lines l on l.price_version_id = v.id"
                " where (%(model)s::uuid is null or v.model_id = %(model)s::uuid)"
                " and (%(status)s::text is null or v.status = %(status)s)"
                " and (%(on)s::timestamptz is null or v.valid_during @> %(on)s::timestamptz)"
                " order by p.code, m.name, v.service_tier, lower(v.valid_during), v.id, l.from_input_tokens, l.unit",
                {"model": model_id, "status": status, "on": on_date},
            )
            tx.audit("price.export", "price", None, after={"rows": len(rows)}, is_write=False)
        return csv_text(
            FILE_COLUMNS,
            (
                [
                    r["provider"],
                    r["model"],
                    r["service_tier"],
                    r["basis"],
                    r["status"],
                    r["starts"].isoformat() if r["starts"] else "",
                    r["ends"].isoformat() if r["ends"] else "",
                    r["unit"],
                    r["from_input_tokens"],
                    money_text(r["usd_per_million"]),
                    r["source"],
                ]
                for r in rows
            ),
        )

    def import_file(self, org: UUID, actor: Actor, text: str) -> list[dict[str, Any]]:
        """Proposes the contract prices of a file: one proposal for each model, tier, kind, period and source.
        Nothing is saved unless every line is right, and a wrong line is named by its line in the file."""
        if "\r" in text.replace("\r\n", ""):
            raise _line_error(1, "Each line must end with a line break, as a spreadsheet saves it.")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        try:
            missing = [c for c in IMPORT_NEEDS if c not in (reader.fieldnames or [])]
            if missing:
                raise _line_error(1, "The first line must name the columns: " + ", ".join(IMPORT_NEEDS) + ".")
            groups: dict[tuple[Any, ...], dict[str, Any]] = {}
            with self._db.change(org, actor) as tx:
                for row in reader:
                    number = reader.line_num
                    if number > TOO_MANY_LINES + 1:
                        raise _line_error(number, f"A file may hold up to {TOO_MANY_LINES} lines.")
                    key, fields = self._read_line(tx, number, row)
                    group = groups.setdefault(key, {**fields, "lines": [], "first_line": number})
                    line = fields["line"]
                    if any(
                        (x["unit"], x["from_input_tokens"]) == (line["unit"], line["from_input_tokens"])
                        for x in group["lines"]
                    ):
                        raise _line_error(number, "This unit already has a price for this step above.")
                    group["lines"].append(line)
                made = []
                for group in groups.values():
                    first = group.pop("first_line")
                    group.pop("line")
                    try:
                        made.append(Models._propose(tx, org, actor, group))
                    except ApiError as refused:
                        raise _line_error(first, refused.message) from None
                return made
        except csv.Error:
            raise _line_error(reader.line_num, "This line cannot be read as part of a CSV file.") from None

    @staticmethod
    def _read_line(tx: Transaction, number: int, row: dict[str, Any]) -> tuple[tuple[Any, ...], dict[str, Any]]:
        if None in row or any(isinstance(v, list) for v in row.values()):
            raise _line_error(number, "This line has more values than the first line has columns.")

        def text(name: str) -> str:
            return str(row.get(name) or "").strip()

        if any(CONTROL.search(str(v or "")) for v in row.values()):
            raise _line_error(number, "A value holds a tab or another control character.")
        model = tx.row(
            "select m.id from catalog.models m join catalog.providers p on p.id = m.provider_id"
            " where p.code = %s and m.name = %s",
            [text("provider")[:60], text("model")[:200]],
        )
        if model is None:
            raise _line_error(number, "There is no such model in the catalog.")
        if tx.row("select from gateway.organization_models where model_id = %s", [model["id"]]) is None:
            raise _line_error(number, "This organization may not use this model.")
        try:
            usd = Decimal(text("usd_per_million"))
            steps = int(text("from_input_tokens") or "0")
            starts = datetime.fromisoformat(text("from")) if text("from") else None
            until = datetime.fromisoformat(text("until")) if text("until") else None
        except InvalidOperation, ValueError:
            raise _line_error(number, "A number or a date here cannot be read.") from None
        if not usd.is_finite() or usd < 0 or usd.as_tuple().exponent < -8 or usd >= 10**12:  # type: ignore[operator]
            raise _line_error(number, "A price is a number of dollars with up to 8 decimals.")
        if not 0 <= steps <= 2_147_483_647:
            raise _line_error(number, "A step is a whole number of input tokens.")
        if any(t is not None and t.tzinfo is None for t in (starts, until)):
            raise _line_error(number, "A start or an end needs its time zone, such as +00:00.")
        if starts is not None and starts < datetime.now(UTC):
            raise _line_error(number, "A price cannot start in the past: that would change the cost of old requests.")
        if until is not None and until <= (starts or datetime.now(UTC)):
            raise _line_error(number, "The end must come after the start.")
        tier = text("service_tier") or "standard"
        basis = text("basis") or "contract_price"
        source = text("source")
        if tier not in ("standard", "batch", "priority", "reserved"):
            raise _line_error(number, "This service tier is not known.")
        if basis not in ("contract_price", "internal_rate"):
            raise _line_error(number, "A file may hold contract prices and internal rates.")
        if not 0 < len(source) <= 300:
            raise _line_error(number, "A source is needed, of up to 300 characters.")
        if text("unit") not in UNITS:
            raise _line_error(number, "This unit is not known.")
        fields = {
            "model_id": model["id"],
            "service_tier": tier,
            "basis": basis,
            "source": source,
            "valid_during": {"from": starts, "until": until},
            "line": {"unit": text("unit"), "from_input_tokens": steps, "usd_per_million": money_text(usd)},
        }
        return (model["id"], tier, basis, starts, until, source), fields

    # Exchange rates, for showing amounts --------------------------------------------------------------------------

    def list_exchange_rates(
        self, actor: Actor, currency: str | None, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 2)
        with self._platform.region_wide("region.exchange_rates", actor) as tx:
            rows = tx.rows(
                "select * from catalog.exchange_rates where (%s::text is null or currency = %s)"
                " and (%s::text is null or (rate_date, currency) < (%s::date, %s::text))"
                " order by rate_date desc, currency desc limit %s",
                [
                    currency,
                    currency,
                    cursor_time(last[0]) if last else None,
                    cursor_time(last[0]) if last else None,
                    str(last[1]) if last else None,
                    limit + 1,
                ],
            )
        found = page(rows, limit, lambda r: [r["rate_date"].isoformat(), r["currency"]])
        return Page([{**r, "units_per_usd": money_text(r["units_per_usd"])} for r in found.items], found.next_cursor)

    def add_exchange_rate(self, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        try:
            with self._platform.region_wide("region.exchange_rates", actor, writable=True) as tx:
                row = tx.row(
                    "insert into catalog.exchange_rates (currency, rate_date, units_per_usd, source)"
                    " values (%s, %s, %s, %s) returning *",
                    [fields["currency"], fields["rate_date"], Decimal(fields["units_per_usd"]), fields["source"]],
                )
                assert row is not None
                record = {**row, "units_per_usd": money_text(row["units_per_usd"])}
                tx.audit("exchange_rate.add", "exchange_rate", f"{row['currency']} {row['rate_date']}", after=record)
        except Taken:
            raise RATE_ADDED from None
        return record

    # What our own servers cost ------------------------------------------------------------------------------------

    @staticmethod
    def _hosting_record(row: dict[str, Any]) -> dict[str, Any]:
        shown = {k: v for k, v in row.items() if k != "organization_id"}
        return {**shown, "servers": money_text(row["servers"]), "cost_usd": money_text(row["cost_usd"])}

    def list_hosting_costs(
        self,
        org: UUID,
        actor: Actor,
        since: datetime | None,
        until: datetime | None,
        deployment_id: UUID | None,
        limit: int,
        cursor: str | None,
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 2)
        with self._db.read(org, actor) as tx:
            rows = self._hosting_rows(tx, since, until, deployment_id, last, limit + 1)
        found = page(rows, limit, lambda r: [r["starts_at"].isoformat(), str(r["deployment_id"])])
        return Page([self._hosting_record(r) for r in found.items], found.next_cursor)

    def export_hosting_costs(
        self,
        org: UUID,
        actor: Actor,
        since: datetime | None,
        until: datetime | None,
        deployment_id: UUID | None,
        cursor: str | None,
    ) -> tuple[str, str | None]:
        """Up to MOST_EXPORTED costs as a file, and the cursor of the next part when there are more."""
        last = decode_cursor(cursor, 2)
        with self._db.change(org, actor) as tx:
            rows = self._hosting_rows(tx, since, until, deployment_id, last, MOST_EXPORTED + 1)
            found = page(rows, MOST_EXPORTED, lambda r: [r["starts_at"].isoformat(), str(r["deployment_id"])])
            tx.audit("hosting_cost.export", "hosting_cost", None, after={"rows": len(found.items)}, is_write=False)
        names = ("deployment_id", "starts_at", "ends_at", "servers", "cost_usd", "source")
        shown = (self._hosting_record(r) for r in found.items)
        return csv_text(names, ([r[n] for n in names] for r in shown)), found.next_cursor

    @staticmethod
    def _hosting_rows(
        tx: Transaction,
        since: datetime | None,
        until: datetime | None,
        deployment_id: UUID | None,
        last: list[Any] | None,
        most: int,
    ) -> list[dict[str, Any]]:
        return tx.rows(
            "select * from usage.hosting_costs where (%(from)s::timestamptz is null or ends_at > %(from)s)"
            " and (%(until)s::timestamptz is null or starts_at < %(until)s)"
            " and (%(d)s::uuid is null or deployment_id = %(d)s::uuid)"
            " and (%(at)s::timestamptz is null or (starts_at, deployment_id) < (%(at)s::timestamptz, %(id)s::uuid))"
            " order by starts_at desc, deployment_id desc limit %(most)s",
            {
                "from": since,
                "until": until,
                "d": deployment_id,
                "at": cursor_time(last[0]) if last else None,
                "id": cursor_id(last[1]) if last else None,
                "most": most,
            },
        )

    def add_hosting_cost(self, org: UUID, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        if fields["ends_at"] <= fields["starts_at"]:
            raise BAD_TIMES
        try:
            with self._db.change(org, actor) as tx:
                hosted = tx.row(
                    "select from gateway.deployments d join gateway.provider_accounts a on a.id = d.account_id"
                    " where d.id = %s and a.is_self_hosted",
                    [fields["deployment_id"]],
                )
                if hosted is None:
                    raise NOT_HOSTED
                row = tx.row(
                    "insert into usage.hosting_costs (organization_id, deployment_id, starts_at, ends_at, servers,"
                    " cost_usd, source) values (%s, %s, %s, %s, %s, %s, %s) returning *",
                    [
                        org,
                        fields["deployment_id"],
                        fields["starts_at"],
                        fields["ends_at"],
                        Decimal(fields["servers"]),
                        Decimal(fields["cost_usd"]),
                        fields["source"],
                    ],
                )
                assert row is not None
                record = self._hosting_record(row)
                tx.audit("hosting_cost.add", "deployment", fields["deployment_id"], after=record)
        except Taken, Overlaps:
            raise COST_ADDED from None
        return record
