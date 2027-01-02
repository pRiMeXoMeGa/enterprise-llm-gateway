"""Published settings: one checked, numbered and signed version of each organization's settings.

After every saved change, Control builds the organization's settings again. If they differ from its newest version,
it checks them all together, signs them and saves them as the next version, then puts that version in Valkey and
tells every Gateway copy. If they are the same, nothing new is made. Every 30 seconds it also goes through all
organizations, so a change that could not be published at once, for example while Valkey was away, follows soon.

A version holds only what the Gateway needs to answer calls. Provider secrets are never in it: only the address of
each secret in the vault. An organization that is not active gets a version that holds only its status, so its
calls stop. Broken settings are never published: the Gateway keeps the last good version and an alert is raised.
"""

import asyncio
import logging
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from llm_control.database import SYSTEM, Database, Period, Transaction, json_value
from llm_shared.cost import money_text
from llm_shared.published_settings import CHANNEL, INDEX, Release, Signer, canonical, release_key, to_text

log = logging.getLogger(__name__)
SWEEP_EVERY = 30  # seconds
MOST_BYTES = 5_000_000
# Names that would hold a secret. A version holds the address of a secret in the vault, never the secret.
# Only the last part of a name counts, so api_key_id, which names a key, is not taken for one.
SECRET_NAME = re.compile(r"(^|[._])(api_key|secret|password|private_key|credential_value)$", re.IGNORECASE)
BROKEN = "The settings could not be published"
# KEYS: the index, the organization's version. ARGV: organization, number, version as text, channel.
PUT_IF_NEWER = """
local there = tonumber(redis.call('HGET', KEYS[1], ARGV[1]) or '0')
if there >= tonumber(ARGV[2]) then return 0 end
redis.call('SET', KEYS[2], ARGV[3])
redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
redis.call('PUBLISH', ARGV[4], ARGV[1] .. ':' .. ARGV[2])
return 1
"""


def _plain(value: object) -> Any:
    """Values as a version keeps them: IDs and times as text, amounts as exact text, never floating point."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        return money_text(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Period):
        return {"from": _plain(value.lower), "until": _plain(value.upper)}
    return value


def build(tx: Transaction) -> dict[str, Any]:
    """The settings of the transaction's organization, as the Gateway needs them. Lists are in a fixed order."""
    org = tx.row("select status, display_currency, time_zone from tenancy.organizations")
    if org is None:
        return {"organization": {"status": "closed"}}
    if org["status"] != "active":
        return {"organization": {"status": org["status"]}}
    prices = tx.rows(
        "select v.id, v.model_id, v.service_tier, v.basis, v.valid_during,"
        " case when v.organization_id is null then 'public' else 'contract' end as kind,"
        " (select jsonb_agg(jsonb_build_object('unit', l.unit, 'from_input_tokens', l.from_input_tokens,"
        "   'usd_per_million', l.usd_per_million::text) order by l.unit, l.from_input_tokens)"
        "  from catalog.price_lines l where l.price_version_id = v.id) as lines"
        " from catalog.price_versions v"
        " join gateway.organization_models om on om.model_id = v.model_id"
        " where v.status = 'approved' and (upper(v.valid_during) is null or upper(v.valid_during) > now())"
        " order by v.model_id, v.service_tier, kind, lower(v.valid_during), v.id"
    )
    for p in prices:
        for line in p["lines"] or []:
            line["usd_per_million"] = money_text(Decimal(line["usd_per_million"]))
    snapshot = {
        "organization": org,
        # With what it can do now, for the Gateway's list of models and its checks of a request.
        "models": tx.rows(
            "select m.id, m.name, m.kind, m.lifecycle, m.vector_space, p.code as provider, m.retires_on,"
            " extract(epoch from coalesce(m.released_on::timestamptz, m.first_seen_at))::bigint as created,"
            " c.context_tokens, c.max_output_tokens, coalesce(c.input_media, '{text}') as input_media,"
            " coalesce(c.supports_tools, false) as supports_tools,"
            " coalesce(c.supports_streaming, false) as supports_streaming,"
            " coalesce(c.reasoning_levels, '{}') as reasoning_levels"
            " from gateway.organization_models om join catalog.models m on m.id = om.model_id"
            " join catalog.providers p on p.id = m.provider_id"
            " left join lateral (select * from catalog.model_capabilities mc where mc.model_id = m.id"
            "  and mc.valid_during @> now() order by lower(mc.valid_during) desc limit 1) c on true"
            " order by m.id"
        ),
        "accounts": tx.rows(
            "select a.id, a.connection_type, a.sign_in_method, a.is_self_hosted, a.endpoint_host, a.base_path,"
            " a.plain_http, a.requests_per_minute, a.tokens_per_minute,"
            " (select c.vault_ref from gateway.credential_versions c where c.account_id = a.id"
            "  and c.status = 'active' order by c.created_at desc limit 1) as vault_ref"
            " from gateway.provider_accounts a where a.status = 'active' order by a.id"
        ),
        # Only what may be used: a connected model of a switched-off account, or a team or model of an archived
        # project, is left out, so switching something off reaches the Gateway.
        "deployments": tx.rows(
            "select d.id, d.account_id, d.model_id, d.provider_model_name, d.service_tier, d.accepts_formats,"
            " d.processing_location, d.status from gateway.deployments d"
            " join gateway.provider_accounts a on a.id = d.account_id and a.status = 'active'"
            " where d.status in ('preview', 'enabled') order by d.id"
        ),
        "project_models": tx.rows(
            "select pm.project_id, pm.model_id, pm.expires_at from gateway.project_models pm"
            " join tenancy.projects p on p.id = pm.project_id and p.status = 'active'"
            " where pm.expires_at is null or pm.expires_at > now() order by pm.project_id, pm.model_id"
        ),
        "projects": tx.rows(
            "select id, name, environment, data_level, content_logging, content_retention_days, on_mismatch,"
            " default_max_output_tokens from tenancy.projects where status = 'active' order by id"
        ),
        "teams": tx.rows(
            "select t.id, t.project_id, t.name from tenancy.teams t"
            " join tenancy.projects p on p.id = t.project_id and p.status = 'active'"
            " where t.status = 'active' order by t.id"
        ),
        "prices": prices,
        # Keys as fingerprints only. A key stops being here when it is revoked or its project, team or owner stops;
        # the Gateway checks its end itself, as time passes without any change.
        "api_keys": tx.rows(
            "select k.id, encode(k.key_hash, 'hex') as fingerprint, k.project_id, k.team_id, k.user_id,"
            " k.service_account_id, k.allowed_ips::text[] as allowed_ips, k.expires_at,"
            " array(select km.model_id from gateway.api_key_models km where km.api_key_id = k.id"
            "  order by km.model_id) as model_ids"
            " from gateway.api_keys k join tenancy.projects p on p.id = k.project_id and p.status = 'active'"
            " where k.revoked_at is null and k.expires_at > now()"
            " and (k.team_id is null or exists (select from tenancy.teams t"
            "  where t.id = k.team_id and t.status = 'active'))"
            " and (k.user_id is null or exists (select from tenancy.organization_members m"
            "  where m.user_id = k.user_id and m.status = 'active'))"
            " and (k.service_account_id is null or exists (select from tenancy.service_accounts s"
            "  where s.id = k.service_account_id and s.status = 'active'))"
            " order by k.id"
        ),
        # Applications that sign in with a short-lived token from their own cloud, as a service account.
        "workloads": tx.rows(
            "select w.id, w.issuer, w.subject, w.audience, s.id as service_account_id, s.project_id"
            " from tenancy.workload_identities w join tenancy.service_accounts s on s.id = w.service_account_id"
            " join tenancy.projects p on p.id = s.project_id and p.status = 'active'"
            " where w.revoked_at is null and s.status = 'active' order by w.id"
        ),
        "budgets": tx.rows(
            "select id, project_id, team_id, user_id, api_key_id, period, time_zone, amount_usd, alert_percents,"
            " at_limit, cheaper_route_id, cheaper_route_from_percent from gateway.budgets b"
            " where status = 'active' and (project_id is null"
            "  or exists (select from tenancy.projects p where p.id = b.project_id and p.status = 'active'))"
            " order by id"
        ),
    }
    plain: dict[str, Any] = _plain(snapshot)
    return plain


def _names(value: object, path: str = "") -> list[str]:
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in [f"{path}{k}", *_names(v, f"{path}{k}.")]]
    if isinstance(value, list):
        return [n for v in value for n in _names(v, path)]
    return []


def check(snapshot: dict[str, Any]) -> list[str]:
    """Problems that would make the Gateway work wrongly. Any problem stops the version."""
    problems = [f"The setting {n} would hold a secret." for n in sorted(set(_names(snapshot))) if SECRET_NAME.search(n)]
    if snapshot.get("organization", {}).get("status") != "active":
        return problems
    models = {m["id"] for m in snapshot["models"]}
    accounts = {a["id"] for a in snapshot["accounts"]}
    projects = {p["id"] for p in snapshot["projects"]}
    for d in snapshot["deployments"]:
        if d["model_id"] not in models:
            problems.append(f"The connected model {d['provider_model_name']} uses a model that is not allowed.")
        if d["account_id"] not in accounts:
            problems.append(f"The connected model {d['provider_model_name']} uses an account that is switched off.")
    problems += [
        f"The team {t['name']} belongs to a project that is not active."
        for t in snapshot["teams"]
        if t["project_id"] not in projects
    ]
    problems += [f"A price of {p['model_id']} has no lines." for p in snapshot["prices"] if not p.get("lines")]
    try:
        size = len(canonical(UUID(int=0), 1, snapshot))
    except TypeError, ValueError:
        return [*problems, "A setting holds a value that cannot be published."]
    if size > MOST_BYTES:
        problems.append(f"The settings are larger than {MOST_BYTES // 1_000_000} MB.")
    return problems


def _release(row: dict[str, Any], organization_id: UUID) -> Release:
    return Release(
        organization_id,
        row["version"],
        row["snapshot"],
        bytes(row["checksum"]),
        bytes(row["signature"]),
        row["signing_key_name"],
    )


class Publisher:
    def __init__(self, db: Database, platform_db: Database, store: Redis, signer: Signer, *, build: Any = build):
        self._db, self._platform_db, self._store, self._signer, self._build = db, platform_db, store, signer, build
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wanted: asyncio.Queue[UUID | None] | None = None

    def in_database(self, organization_id: UUID) -> Release | None:
        """Saves a new version if the settings changed, in one transaction. Returns the newest good version."""
        with self._db.change(organization_id, SYSTEM) as tx:
            # One publisher at a time for each organization, so two copies of Control never take the same number.
            tx.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", ["settings:" + str(organization_id)])
            latest = tx.row(
                "select version, snapshot, checksum, signature, signing_key_name from ops.settings_releases"
                " where published_at is not null order by version desc limit 1"
            )
            snapshot = self._build(tx)
            if latest is not None and latest["snapshot"] == snapshot:
                return _release(latest, organization_id)
            problems = check(snapshot)
            if problems:
                self._alert(tx, problems)
                return None if latest is None else _release(latest, organization_id)
            self._close_alert(tx)
            newest = tx.row("select coalesce(max(version), 0) + 1 as next from ops.settings_releases")
            release = self._signer.sign(organization_id, newest["next"] if newest else 1, snapshot)
            tx.execute(
                "insert into ops.settings_releases (organization_id, version, snapshot, checksum, signature,"
                " signing_key_name, published_at) values (%s, %s, %s, %s, %s, %s, now())",
                [
                    organization_id,
                    release.version,
                    json_value(snapshot),
                    release.checksum,
                    release.signature,
                    release.key_name,
                ],
            )
            tx.audit(
                "settings.publish",
                "settings_release",
                release.version,
                after={"version": release.version, "signing_key_name": release.key_name},
            )
            return release

    def _alert(self, tx: Transaction, problems: list[str]) -> None:
        if tx.row("select 1 from ops.alerts where title = %s and closed_at is null", [BROKEN]) is not None:
            return  # one open alert is enough
        log.error("Settings could not be published", extra={"organization_id": str(tx.organization_id)})
        made = tx.row(
            "insert into ops.alerts (organization_id, severity, title, details) values (%s, 'critical', %s, %s)"
            " returning id",
            [tx.organization_id, BROKEN, json_value({"problems": problems})],
        )
        tx.audit("alert.open", "alert", made["id"] if made else None, after={"title": BROKEN, "problems": problems})

    def _close_alert(self, tx: Transaction) -> None:
        """Settings can be published again: the alert about broken ones is over."""
        closed = tx.rows(
            "update ops.alerts set closed_at = now() where title = %s and closed_at is null returning id", [BROKEN]
        )
        for alert in closed:
            tx.audit("alert.close", "alert", alert["id"], after={"title": BROKEN})

    async def put(self, release: Release) -> None:
        """Puts the version in Valkey unless a version as new is there already, then tells the Gateway copies."""
        # One step in Valkey, so two copies of Control can never put an older version over a newer one.
        await self._store.eval(
            PUT_IF_NEWER,
            2,
            INDEX,
            release_key(release.organization_id),
            str(release.organization_id),
            release.version,
            to_text(release),
            CHANNEL,
        )

    async def publish(self, organization_id: UUID) -> Release | None:
        release = await asyncio.to_thread(self.in_database, organization_id)
        if release is not None:
            await self.put(release)
        return release

    def _all(self) -> list[UUID]:
        with self._platform_db.region_wide("region.organizations", SYSTEM) as tx:
            return [r["id"] for r in tx.rows("select id from tenancy.organizations order by id")]

    async def publish_all(self) -> None:
        for organization_id in await asyncio.to_thread(self._all):
            try:
                await self.publish(organization_id)
            except Exception:
                log.exception("Could not publish settings", extra={"organization_id": str(organization_id)})

    def changed(self, organizations: set[UUID | None]) -> None:
        """Told after every saved change, from any thread. None means a change for the whole region."""
        loop, wanted = self._loop, self._wanted
        if loop is None or wanted is None or loop.is_closed():
            return  # not running: the first round after a start publishes everything
        for organization_id in organizations:
            loop.call_soon_threadsafe(wanted.put_nowait, organization_id)

    async def run(self, sweep_every: float = SWEEP_EVERY) -> None:
        """Publishes every organization at start and every 30 seconds, and each changed one at once."""
        self._loop, self._wanted = asyncio.get_running_loop(), asyncio.Queue()
        while True:
            try:
                await self.publish_all()
            except Exception:  # the database may be away for a moment: the next round tries again
                log.exception("Could not go through the organizations to publish their settings")
            try:
                async with asyncio.timeout(sweep_every):
                    while True:
                        organization_id = await self._wanted.get()
                        if organization_id is None:
                            break  # something of the whole region changed: publish every organization now
                        try:
                            await self.publish(organization_id)
                        except Exception:
                            log.exception("Could not publish settings; trying again in the next round")
            except TimeoutError:
                pass
