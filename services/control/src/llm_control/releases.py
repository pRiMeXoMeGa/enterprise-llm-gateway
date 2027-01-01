"""Published settings as people see them: the versions of an organization, and which one each Gateway copy uses.

The signature and checksum are for the Gateway and are never shown. Nor is the address of a provider secret in
the vault: a version shows only whether an account has a secret.
"""

from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database
from llm_control.permissions import NOT_FOUND
from llm_shared.pages import Page, cursor_number, cursor_text, decode_cursor, page


def _shown(row: dict[str, Any]) -> dict[str, Any]:
    snapshot = dict(row["snapshot"])
    if isinstance(snapshot.get("accounts"), list):
        snapshot["accounts"] = [
            {**{k: v for k, v in a.items() if k != "vault_ref"}, "has_secret": a.get("vault_ref") is not None}
            for a in snapshot["accounts"]
        ]
    return {**row, "snapshot": snapshot}


class Releases:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select organization_id, version, snapshot, signing_key_name, kind, reason, created_by, created_at,"
                " restored_from, approved_by, published_at from ops.settings_releases"
                " where (%s::bigint is null or version < %s)"
                " order by version desc limit %s",
                [cursor_number(last[0]) if last else None, cursor_number(last[0]) if last else None, limit + 1],
            )
        found = page(rows, limit, lambda r: [r["version"]])
        return Page([_shown(r) for r in found.items], found.next_cursor)

    def get(self, org: UUID, actor: Actor, version: int) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            row = tx.row(
                "select organization_id, version, snapshot, signing_key_name, kind, reason, created_by, created_at,"
                " restored_from, approved_by, published_at from ops.settings_releases where version = %s",
                [version],
            )
        if row is None:
            raise NOT_FOUND
        return _shown(row)

    def instances(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select organization_id, instance_name, settings_version, confirmed_at from ops.gateway_instances"
                " where (%s::text is null or instance_name > %s) order by instance_name limit %s",
                [cursor_text(last[0]) if last else None, cursor_text(last[0]) if last else None, limit + 1],
            )
        return page(rows, limit, lambda r: [r["instance_name"]])
