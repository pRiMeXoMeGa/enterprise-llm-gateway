"""The audit log: search it, export it, and check that it is intact.

Each organization has its own log, and the region has one more. Every entry carries the fingerprint of the one
before it, and the database refuses to change or remove an entry. Someone with full control of the database server
could still switch that off, so the log is checked in two ways:

- The chain: an entry whose fingerprint no longer fits its content, or a gap in the numbers, is found at once.
- The copies: every hour the Worker copies the newest fingerprint of each log to a separate place, a folder by
  default. An entry that was copied must still be there, unchanged. That finds an end that was cut off, also when
  new entries were written in its place, which the chain alone cannot show.

Values whose name says they hold a secret are removed when an entry is written, and again when it is shown.
"""

import csv
import io
import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database
from llm_shared.logs import clean
from llm_shared.pages import Page, cursor_number, decode_cursor, page

log = logging.getLogger(__name__)

REGION_LOG = "region"  # the name of the region's own log, beside one per organization
MOST_EXPORTED = 100_000  # rows in one export: a narrower search finds the rest
FIELDS = (
    "organization_id",
    "position",
    "id",
    "happened_at",
    "actor_kind",
    "actor_id",
    "action",
    "is_write",
    "succeeded",
    "resource_kind",
    "resource_id",
    "before_value",
    "after_value",
    "reason",
    "ip_address",
    "session_id",
)


@dataclass(frozen=True)
class Copy:
    position: int
    entry_hash: bytes
    copied_at: datetime


class FingerprintFolder:
    """The separate place: one file for each log, to which a line is only ever added."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _file(self, name: str) -> Path:
        return self._path / f"{name}.jsonl"

    def copies(self, name: str) -> list[Copy]:
        """Every copy of this log, oldest first. None yet when the folder or the file does not exist."""
        try:
            lines = self._file(name).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        found = []
        for line in lines:
            item = json.loads(line)
            found.append(
                Copy(item["position"], bytes.fromhex(item["entry_hash"]), datetime.fromisoformat(item["copied_at"]))
            )
        return found

    def add(self, name: str, position: int, entry_hash: bytes) -> None:
        line = json.dumps(
            {"position": position, "entry_hash": entry_hash.hex(), "copied_at": datetime.now(UTC).isoformat()}
        )
        with self._file(name).open("a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())


def copy_newest_fingerprints(db: Database, folder: FingerprintFolder) -> int:
    """The Worker's hourly work: copies each log's newest fingerprint that is not copied yet. Returns how many."""
    with db.region_wide("audit.copy_fingerprints", Actor("system")) as tx:
        heads = tx.rows("select organization_id, last_position, entry_hash from ops.audit_heads()")
    copied = 0
    for head in heads:
        name = REGION_LOG if head["organization_id"] is None else str(head["organization_id"])
        before = folder.copies(name)
        if before and before[-1].position >= head["last_position"]:
            continue
        folder.add(name, head["last_position"], bytes(head["entry_hash"]))
        copied += 1
    log.info("Copied the newest fingerprint of %s audit logs", copied)
    return copied


@dataclass(frozen=True)
class Search:
    since: datetime | None = None
    until: datetime | None = None
    actor_id: UUID | None = None
    action: str | None = None
    resource_kind: str | None = None
    succeeded: bool | None = None
    include_reads: bool = False


# The entries of the organization that a search finds. Row-level security shows no other organization's entries.
FOUND = (
    "select * from ops.audit_events where organization_id = %(org)s"
    " and (%(since)s::timestamptz is null or happened_at >= %(since)s)"
    " and (%(until)s::timestamptz is null or happened_at < %(until)s)"
    " and (%(actor)s::uuid is null or actor_id = %(actor)s)"
    " and (%(action)s::text is null or action = %(action)s)"
    " and (%(kind)s::text is null or resource_kind = %(kind)s)"
    " and (%(succeeded)s::boolean is null or succeeded = %(succeeded)s)"
    " and (%(reads)s or is_write)"
    " and (%(after)s::bigint is null or position < %(after)s)"
    " order by position desc limit %(limit)s"
)


def _record(row: dict[str, Any]) -> dict[str, Any]:
    shown = {k: row[k] for k in FIELDS}
    shown["before_value"] = clean(row["before_value"])
    shown["after_value"] = clean(row["after_value"])
    shown["ip_address"] = None if row["ip_address"] is None else str(row["ip_address"])
    return shown


def _cell(value: Any) -> str:
    """A cell a spreadsheet shows as text: a formula is never run."""
    text = "" if value is None else json.dumps(value) if isinstance(value, dict | list) else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


class AuditLog:
    def __init__(self, db: Database, folder: FingerprintFolder) -> None:
        self._db = db  # the admin website's login, one organization at a time
        self._folder = folder

    def _params(self, org: UUID, search: Search, after: int | None, limit: int) -> dict[str, Any]:
        return {
            "org": org,
            "since": search.since,
            "until": search.until,
            "actor": search.actor_id,
            "action": search.action,
            "kind": search.resource_kind,
            "succeeded": search.succeeded,
            "reads": search.include_reads,
            "after": after,
            "limit": limit,
        }

    def search(self, org: UUID, actor: Actor, search: Search, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = cursor_number(last[0]) if last else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(FOUND, self._params(org, search, after, limit + 1))
        found = page(rows, limit, lambda r: [r["position"]])
        return Page([_record(r) for r in found.items], found.next_cursor)

    def export(self, org: UUID, actor: Actor, search: Search) -> str:
        """The entries found, as CSV. The export itself is written down, as a read."""
        with self._db.change(org, actor) as tx:
            rows = tx.rows(FOUND, self._params(org, search, None, MOST_EXPORTED))
            tx.audit(
                "audit.export",
                "audit_log",
                org,
                after={"rows": len(rows), "search": {k: v for k, v in vars(search).items() if v not in (None, False)}},
                is_write=False,
            )
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        for row in rows:
            shown = _record(row)
            writer.writerow([_cell(shown[k]) for k in FIELDS])
        return out.getvalue()

    def verify(self, org: UUID, actor: Actor) -> dict[str, Any]:
        """Checks the chain and every copied fingerprint. The check itself is written down, as a read."""
        copies = self._folder.copies(str(org))
        with self._db.change(org, actor) as tx:
            chain = tx.row("select broken_position from ops.first_broken_audit_entry(%s)", [org])
            missing = tx.row(
                "select c.position from unnest(%s::bigint[], %s::bytea[]) as c (position, entry_hash)"
                " left join ops.audit_events e on e.organization_id = %s and e.position = c.position"
                " where e.entry_hash is distinct from c.entry_hash order by c.position limit 1",
                [[c.position for c in copies], [c.entry_hash for c in copies], org],
            )
            count = tx.row("select count(*) as n from ops.audit_events where organization_id = %s", [org])
            assert count is not None
            broken = [r["broken_position"] for r in (chain,) if r] + [r["position"] for r in (missing,) if r]
            found = {
                "is_intact": not broken,
                "first_broken_position": min(broken) if broken else None,
                "entries": int(count["n"]),
                "last_copied_at": copies[-1].copied_at if copies else None,
            }
            tx.audit("audit.verify", "audit_log", org, after=found, is_write=False)
        return found

    def refused(self, org: UUID, actor: Actor, operation: str) -> None:
        """A member tried something their roles do not allow."""
        with self._db.change(org, actor) as tx:
            tx.audit("access.refused", "operation", operation, is_write=False, succeeded=False)
