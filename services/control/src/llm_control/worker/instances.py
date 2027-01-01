"""Which settings each Gateway copy uses. The Gateway has no database login, so the Worker writes it down.

Every copy reports in Valkey, every few seconds, the version it uses for each organization and any version it
refused. The Worker copies a change of version into ops.gateway_instances, with an audit entry, and raises one
alert for each refused version, so a broken or forged version is noticed and the old one stays in use.
"""

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from llm_control.database import SYSTEM, Database, InUse, json_value
from llm_shared.published_settings import INSTANCES

log = logging.getLogger(__name__)
COPY_EVERY = 2  # seconds
REFUSED = "A Gateway copy refused a settings version"


async def reports(store: Redis) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    async for key in store.scan_iter(match=INSTANCES + "*", count=100):
        text = await store.get(key)
        if text is None:
            continue
        try:
            report = json.loads(text)
        except ValueError:
            continue
        if isinstance(report, dict):
            found[key.decode().removeprefix(INSTANCES)] = report
    return found


class InstanceReports:
    """Copies what changed since the last look only, so a quiet region costs no database work."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._seen: dict[tuple[str, str], object] = {}

    async def copy(self, store: Redis) -> None:
        for name, report in (await reports(store)).items():
            try:
                await asyncio.to_thread(self.write_down, name, report)
            except Exception:  # one copy's report never stops the others
                log.exception("Could not write down a Gateway copy's report", extra={"instance": name})

    def write_down(self, name: str, report: dict[str, Any]) -> None:
        """One copy's report: a new version in use, and each refused version, in each organization's own log."""
        versions, refused = report.get("versions"), report.get("refused")
        if not isinstance(versions, dict) or not isinstance(refused, dict):
            log.warning("A Gateway copy sent a report that cannot be read", extra={"instance": name})
            return
        for raw in set(versions) | set(refused):
            now = (versions.get(raw), json.dumps(refused.get(raw), sort_keys=True))
            if self._seen.get((name, raw)) == now:
                continue
            try:
                with self._db.change(UUID(raw), SYSTEM) as tx:
                    if isinstance(versions.get(raw), int) and 1 <= versions[raw] < 2**63:
                        _in_use(tx, name, versions[raw])
                    if isinstance(refused.get(raw), dict):
                        _refused(tx, name, refused[raw])
            except ValueError, InUse:
                log.warning("A Gateway copy reported an organization that does not exist", extra={"instance": name})
            self._seen[(name, raw)] = now


def _in_use(tx: Any, name: str, version: int) -> None:
    # Read first: an insert that finds the row locks it, and a change without an audit entry is undone.
    if tx.row(
        "select 1 from ops.gateway_instances where instance_name = %s and settings_version = %s", [name, version]
    ):
        return
    tx.execute(
        "insert into ops.gateway_instances (organization_id, instance_name, settings_version)"
        " values (%s, %s, %s) on conflict (organization_id, instance_name) do update"
        " set settings_version = excluded.settings_version, confirmed_at = now()",
        [tx.organization_id, name, version],
    )
    tx.audit("gateway.settings_in_use", "gateway_instance", name, after={"settings_version": version})


def _refused(tx: Any, name: str, refusal: dict[str, Any]) -> None:
    details = {"instance": name, "version": refusal.get("version"), "reason": str(refusal.get("reason", ""))[:300]}
    if tx.row(
        "select 1 from ops.alerts where title = %s and details @> %s",
        [REFUSED, json_value({"instance": name, "version": details["version"]})],
    ):
        return  # one alert for each refused version
    log.error("A Gateway copy refused a settings version", extra={"instance": name, "version": details["version"]})
    made = tx.row(
        "insert into ops.alerts (organization_id, severity, title, details) values (%s, 'critical', %s, %s)"
        " returning id",
        [tx.organization_id, REFUSED, json_value(details)],
    )
    tx.audit("alert.open", "alert", made["id"] if made else None, after={"title": REFUSED, **details})
