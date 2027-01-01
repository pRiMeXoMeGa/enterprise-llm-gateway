"""The part of the start check that needs the database: the region row, approved locations and providers.

On the first start it writes the region row from the region file. On every later start it stops if the row,
an approved location or the address of a provider account does not belong to the region.
"""

from pydantic import AnyHttpUrl

from llm_control.database import SYSTEM, Database
from llm_shared.region import TRIAL_LOCATION, Region, provider_allowed_here
from llm_shared.settings import StartRefused


def web_address(url: AnyHttpUrl) -> str:
    return str(url).rstrip("/")


def check_region(db: Database, region: Region, public_url: AnyHttpUrl, *, trial: bool) -> None:
    """Raises StartRefused listing every problem. trial: the built-in test model is on."""
    expected = {
        "code": region.name,
        "web_address": web_address(public_url),
        "time_zone": region.time_zone,
        "currency": region.currency,
    }
    problems: list[str] = []
    with db.region_wide("region.start_check", SYSTEM, writable=True) as tx:
        row = tx.row("select code, web_address, time_zone, currency from ops.region")
        if row is None:
            values = {**expected, "is_trial": trial}
            tx.execute(
                "insert into ops.region (code, web_address, time_zone, currency, is_trial)"
                " values (%(code)s, %(web_address)s, %(time_zone)s, %(currency)s, %(is_trial)s)",
                values,
            )
            tx.audit("region.create", "region", region.name, after=values, reason="The first start of this copy")
            if trial:
                # The test model's place, so a trial can use the test model at once. It exists only in a trial.
                place = {
                    "code": TRIAL_LOCATION,
                    "description": "This computer, for trying the product only",
                    "source_url": "docs/architecture/regions.md",
                }
                tx.execute(
                    "insert into ops.approved_locations (code, description, checked_at, source_url, trial_only)"
                    " values (%(code)s, %(description)s, now(), %(source_url)s, true)",
                    place,
                )
                tx.audit("location.create", "location", TRIAL_LOCATION, after=place, reason="A trial copy")
        else:
            row["currency"] = row["currency"].strip()
            for name, want in expected.items():
                if row[name] != want:
                    setting = {"web_address": "PUBLIC_URL"}.get(name, "the region file")
                    shown = {"code": "region"}.get(name, name.replace("_", " "))
                    problems.append(
                        f"The database belongs to a copy whose {shown} is {row[name]!r},"
                        f" but {setting} says {want!r}. A copy never moves to another region."
                    )
        for loc in tx.rows("select code, trial_only from ops.approved_locations order by code"):
            if loc["code"] not in region.location_codes() and not (loc["trial_only"] and loc["code"] == TRIAL_LOCATION):
                problems.append(
                    f"The approved location {loc['code']!r} is not in the {region.name} region file."
                    " Add it there only if models really process requests inside the region."
                )
        hosts = tx.rows(
            "select distinct endpoint_host, is_self_hosted from gateway.provider_accounts where status = 'active'"
            " order by 1"
        )
        for account in hosts:
            if not provider_allowed_here(account["endpoint_host"], region, own_server=account["is_self_hosted"]):
                problems.append(
                    f"A provider account uses the address {account['endpoint_host']!r}, which is not a provider"
                    f" address of the {region.name} region. Switch the account off, or fix the address."
                )
        if problems:
            raise StartRefused(problems)
