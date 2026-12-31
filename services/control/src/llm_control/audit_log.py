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
import hashlib
import io
import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_shared.logs import clean
from llm_shared.pages import Page, cursor_number, decode_cursor, page

# The content of each entry as text, built only with the database's own, built-in functions: never with code in the
# ops schema, which someone in control of the database could rewrite. The same text as ops.audit_entry_hash.
CONTENT = (
    "select position, previous_hash, entry_hash, concat_ws('|',"
    " encode(previous_hash, 'hex'), coalesce(organization_id::text, 'region'), position::text, id::text,"
    " extract(epoch from happened_at)::text, actor_kind, coalesce(actor_id::text, '-'), action,"
    " is_write::text, succeeded::text, resource_kind, coalesce(resource_id, '-'),"
    " coalesce(before_value::text, '-'), coalesce(after_value::text, '-'), coalesce(reason, '-'),"
    " coalesce(ip_address::text, '-'), coalesce(session_id::text, '-')) as content"
    " from ops.audit_events where organization_id = %s and position > %s and position <= %s"
    " order by position limit %s"
)
CHECKED_AT_ONCE = 5_000  # entries read at a time while checking

log = logging.getLogger(__name__)

REGION_LOG = "region"  # the name of the region's own log, beside one per organization
MOST_EXPORTED = 10_000  # rows in one export file: the reply names the cursor of the next part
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


@dataclass(frozen=True)
class Copies:
    found: list[Copy]  # oldest first
    damaged: int  # lines that cannot be read, such as one cut off by a crash: skipped, and counted


def _copy(line: str) -> Copy | None:
    try:
        item = json.loads(line)
        return Copy(int(item["position"]), bytes.fromhex(item["entry_hash"]), datetime.fromisoformat(item["copied_at"]))
    except ValueError, KeyError, TypeError:
        return None


class FingerprintFolder:
    """The separate place: one file for each log, to which a line is only ever added."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _file(self, name: str) -> Path:
        return self._path / f"{name}.jsonl"

    def copies(self, name: str) -> Copies:
        """Every copy of this log. None yet when the folder or the file does not exist."""
        try:
            lines = self._file(name).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return Copies([], 0)
        read = [_copy(line) for line in lines if line.strip()]
        found = [c for c in read if c is not None]
        return Copies(found, len(read) - len(found))

    def add(self, name: str, position: int, entry_hash: bytes) -> None:
        line = json.dumps(
            {"position": position, "entry_hash": entry_hash.hex(), "copied_at": datetime.now(UTC).isoformat()}
        )
        with self._file(name).open("a+b") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() > 0:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    line = "\n" + line  # a copy cut off halfway stays a damaged line of its own
            f.write((line + "\n").encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())


def copy_newest_fingerprints(db: Database, folder: FingerprintFolder) -> int:
    """The Worker's hourly work: copies each log's newest fingerprint that is not copied yet. Returns how many.

    A log whose copy fails does not stop the others: the failure is logged and the next round tries again."""
    with db.region_wide("audit.copy_fingerprints", Actor("system")) as tx:
        heads = tx.rows("select organization_id, last_position, entry_hash from ops.audit_heads()")
    copied = failed = 0
    for head in heads:
        name = REGION_LOG if head["organization_id"] is None else str(head["organization_id"])
        try:
            before = folder.copies(name).found
            if before and before[-1].position >= head["last_position"]:
                continue
            folder.add(name, head["last_position"], bytes(head["entry_hash"]))
            copied += 1
        except OSError:
            failed += 1
            log.exception("Could not copy the newest fingerprint of one audit log (%s)", name)
    log.info("Copied the newest fingerprint of %s audit logs; %s failed", copied, failed)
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
    def __init__(self, db: Database, folder: FingerprintFolder, copy_seconds: int) -> None:
        self._db = db  # the admin website's login, one organization at a time
        self._folder = folder
        self._late_after = timedelta(seconds=2 * copy_seconds)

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

    def _after(self, cursor: str | None) -> int | None:
        last = decode_cursor(cursor, 1)
        return cursor_number(last[0]) if last else None

    def search(self, org: UUID, actor: Actor, search: Search, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        with self._db.read(org, actor) as tx:
            rows = tx.rows(FOUND, self._params(org, search, self._after(cursor), limit + 1))
        found = page(rows, limit, lambda r: [r["position"]])
        return Page([_record(r) for r in found.items], found.next_cursor)

    def export(self, org: UUID, actor: Actor, search: Search, cursor: str | None) -> tuple[str, str | None]:
        """The entries found as CSV, up to MOST_EXPORTED, and the cursor of the next part if there are more.
        The export itself is written down, as a read."""
        after = self._after(cursor)
        with self._db.change(org, actor) as tx:
            rows = tx.rows(FOUND, self._params(org, search, after, MOST_EXPORTED + 1))
            found = page(rows, MOST_EXPORTED, lambda r: [r["position"]])
            asked = {k: v for k, v in vars(search).items() if v not in (None, False)}
            tx.audit(
                "audit.export",
                "audit_log",
                org,
                after={"rows": len(found.items), "search": asked, "part": after is not None},
                is_write=False,
            )
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        for row in found.items:
            shown = _record(row)
            writer.writerow([_cell(shown[k]) for k in FIELDS])
        return out.getvalue(), found.next_cursor

    def _first_broken(self, tx: Transaction, org: UUID, copies: list[Copy]) -> int | None:
        """Works out every fingerprint here, in order, and compares the copies on the way. The first entry that was
        changed, removed or cut off, or None."""
        newest = tx.row("select max(position) as p from ops.audit_events where organization_id = %s", [org])
        last = int(newest["p"]) if newest and newest["p"] is not None else 0
        copied = {c.position: c.entry_hash for c in copies}
        position, previous = 0, b"\x00"
        while position < last:
            rows = tx.rows(CONTENT, [org, position, last, CHECKED_AT_ONCE])
            if not rows:
                return position + 1  # the entries up to the newest are no longer there
            for row in rows:
                entry_hash = bytes(row["entry_hash"])
                if (
                    row["position"] != position + 1
                    or bytes(row["previous_hash"]) != previous
                    or hashlib.sha256(row["content"].encode("utf-8")).digest() != entry_hash
                    or copied.get(row["position"], entry_hash) != entry_hash
                ):
                    return int(position + 1)
                position, previous = row["position"], entry_hash
        beyond = [p for p in copied if p > last]
        return min(beyond) if beyond else None  # a copy of an entry that is no longer there: the end was cut off

    def verify(self, org: UUID, actor: Actor) -> dict[str, Any]:
        """Checks the chain and every copied fingerprint. The check itself is written down, as a read."""
        copies = self._folder.copies(str(org))
        newest_copy = copies.found[-1] if copies.found else None
        with self._db.change(org, actor) as tx:
            broken = self._first_broken(tx, org, copies.found)
            count = tx.row("select count(*) as n from ops.audit_events where organization_id = %s", [org])
            late = tx.row(
                "select exists (select 1 from ops.audit_events where organization_id = %s and position > %s"
                " and happened_at < now() - %s) as late",
                [org, newest_copy.position if newest_copy else 0, self._late_after],
            )
            assert count is not None and late is not None
            found = {
                "is_intact": broken is None,
                "first_broken_position": broken,
                "entries": int(count["n"]),
                "last_copied_at": newest_copy.copied_at if newest_copy else None,
                "copies_late": bool(late["late"]),
                "damaged_copies": copies.damaged,
            }
            tx.audit("audit.verify", "audit_log", org, after=found, is_write=False)
        return found

    def refused(self, org: UUID, actor: Actor, operation: str) -> None:
        """A member tried something their roles do not allow. The same try by the same person is written down once
        a minute, so nobody can fill the log with it."""
        with self._db.change(org, actor) as tx:
            again = tx.row(
                "select 1 from ops.audit_events where organization_id = %s"
                " and happened_at > now() - interval '1 minute' and action = 'access.refused'"
                " and actor_id is not distinct from %s and resource_id = %s limit 1",
                [org, actor.id, operation],
            )
            if again is None:
                tx.audit("access.refused", "operation", operation, is_write=False, succeeded=False)
