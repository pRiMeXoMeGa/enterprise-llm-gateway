"""API keys: made, listed, replaced and revoked. The key itself is shown once and kept only as a fingerprint.

- A key reads `gw_<region>_` and 43 random characters (32 bytes), so a key sent to another region can be told
  apart. Its SHA-256 fingerprint is kept, and the first and last characters for people to recognise it.
- A key belongs to one project, and to the person who made it or to a service account of that project. It may
  name a team of the project, the models it may use (none: every model of the project), the addresses it may
  come from (none: any) and its end, at most a year ahead.
- Who may do what, in a project: keys.manage for every key of the project, keys.manage_own for one's own keys
  only, keys.read to see every key. A role for the whole organization counts in every project, a project role
  only in its own. A key someone may not see is treated as missing.
- Replacing a key makes a new one with the same settings. The old one keeps working for the overlap asked for,
  at most a week, then stops. Revoking stops a key at once. Every change is saved with its audit entry, and the
  Gateway hears of it through the published settings.
"""

import hashlib
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.permissions import NOT_ALLOWED, NOT_FOUND
from llm_shared.errors import ApiError
from llm_shared.pages import Page, cursor_id, decode_cursor, page

LONGEST = timedelta(days=366)
LONGEST_OVERLAP_HOURS = 168
KEY_COLUMNS = (
    "organization_id",
    "id",
    "project_id",
    "team_id",
    "user_id",
    "service_account_id",
    "name",
    "key_prefix",
    "last_four",
    "allowed_ips",
    "created_by",
    "created_at",
    "expires_at",
    "revoked_at",
    "replaced_by",
    "last_used_at",
)
KEY_STOPPED = ApiError(409, "key_not_active", "This key is revoked, replaced or past its end.")
TEAM_LEFT = ApiError(
    409, "key_team_left", "You are no longer in this key's team, so it cannot be replaced. Make a new key instead."
)


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


def fingerprint(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()


def new_key(region: str) -> tuple[str, str, str]:
    """A new key, the start people see, and its last four characters."""
    prefix = f"gw_{region}_"
    random = secrets.token_urlsafe(32)
    return prefix + random, prefix + random[:4], random[-4:]


@dataclass(frozen=True)
class Rights:
    """What one person may do with keys, project by project."""

    user_id: UUID
    everywhere: frozenset[str]  # permissions for the whole organization
    in_projects: dict[str, frozenset[UUID]]

    def _has(self, permission: str, project: UUID) -> bool:
        return permission in self.everywhere or project in self.in_projects.get(permission, frozenset())

    def manages_all(self, project: UUID) -> bool:
        return self._has("keys.manage", project)

    def manages_own(self, project: UUID) -> bool:
        return self.manages_all(project) or self._has("keys.manage_own", project)

    def sees(self, key: dict[str, Any]) -> bool:
        project = key["project_id"]
        mine = key["user_id"] == self.user_id and self.manages_own(project)
        return mine or self.manages_all(project) or self._has("keys.read", project)

    def changes(self, key: dict[str, Any]) -> bool:
        project = key["project_id"]
        return self.manages_all(project) or (key["user_id"] == self.user_id and self.manages_own(project))


def _record(row: dict[str, Any], models: list[UUID]) -> dict[str, Any]:
    return {
        **{k: row[k] for k in KEY_COLUMNS},
        "allowed_ips": [str(n) for n in row["allowed_ips"]],
        "model_ids": models,
    }


def networks(given: list[str]) -> list[str]:
    """Each address or range in its plain written form, such as 10.1.0.0/16. A single address is one range."""
    found = []
    for text in given:
        try:
            found.append(str(ipaddress.ip_network(text.strip(), strict=False)))
        except ValueError:
            raise _invalid("allowed_ips", f"{text!r} is not an IP address or range, such as 10.1.0.0/16.") from None
    return sorted(set(found))


class ApiKeys:
    def __init__(self, db: Database, region: str) -> None:
        self._db = db
        self._region = region

    @staticmethod
    def _models(tx: Transaction, key_id: UUID) -> list[UUID]:
        rows = tx.rows("select model_id from gateway.api_key_models where api_key_id = %s order by model_id", [key_id])
        return [r["model_id"] for r in rows]

    def _key(self, tx: Transaction, rights: Rights, key_id: UUID, *, lock: bool = False) -> dict[str, Any]:
        query = (
            "select * from gateway.api_keys where id = %s for update"
            if lock
            else "select * from gateway.api_keys where id = %s"
        )
        row = tx.row(query, [key_id])
        if row is None or not rights.sees(row):
            raise NOT_FOUND
        if not rights.changes(row) and lock:
            raise NOT_ALLOWED
        return row

    def list(
        self,
        org: UUID,
        actor: Actor,
        rights: Rights,
        filters: dict[str, Any],
        limit: int,
        cursor: str | None,
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = cursor_id(last[0]) if last else None
        found: list[dict[str, Any]] = []
        with self._db.read(org, actor) as tx:
            # Keys someone may not see are skipped, so a page is filled from the ones after them.
            while len(found) <= limit:
                rows = tx.rows(
                    "select * from gateway.api_keys"
                    " where (%(project)s::uuid is null or project_id = %(project)s)"
                    " and (%(team)s::uuid is null or team_id = %(team)s)"
                    " and (%(user)s::uuid is null or user_id = %(user)s)"
                    " and (%(before)s::timestamptz is null or expires_at < %(before)s)"
                    " and (%(after)s::uuid is null or id > %(after)s::uuid) order by id limit %(limit)s",
                    {**filters, "after": after, "limit": limit + 1},
                )
                found += [r for r in rows if rights.sees(r)]
                if len(rows) <= limit:
                    break
                after = rows[-1]["id"]
            shown = page(found[: limit + 1], limit, lambda r: [str(r["id"])])
            items = [_record(r, self._models(tx, r["id"])) for r in shown.items]
        return Page(items, shown.next_cursor)

    def _check(self, tx: Transaction, rights: Rights, fields: dict[str, Any], *, replacing: bool = False) -> None:
        """What a key needs, when it is made and when it is replaced. A replacement keeps the old end."""
        project = fields["project_id"]
        found = tx.row("select status from tenancy.projects where id = %s for share", [project])
        if found is None or not rights.manages_own(project):
            raise _invalid("project_id", "Choose a project of this organization where you may make keys.")
        if found["status"] != "active":
            raise ApiError(409, "project_archived", "This project is archived, so nothing new goes into it.")
        if fields.get("service_account_id") is not None:
            if not rights.manages_all(project):
                raise NOT_ALLOWED  # one's own keys only
            account = tx.row(
                "select from tenancy.service_accounts where id = %s and project_id = %s and status = 'active'",
                [fields["service_account_id"], project],
            )
            if account is None:
                raise _invalid("service_account_id", "Choose an active service account of this project.")
        if fields.get("team_id") is not None:
            team = tx.row(
                # Shared lock: waits for a change of the team or its members that is going on (they lock it).
                "select from tenancy.teams where id = %s and project_id = %s and status = 'active' for share",
                [fields["team_id"], project],
            )
            if team is None:
                raise _invalid("team_id", "Choose an active team of this project.")
            # Someone who manages only their own keys may name only a team they are in (the owner's decision of
            # 2027-01-02): the key's usage counts for that team.
            if not rights.manages_all(project) and (
                tx.row(
                    "select from tenancy.team_members where team_id = %s and user_id = %s",
                    [fields["team_id"], rights.user_id],
                )
                is None
            ):
                raise TEAM_LEFT if replacing else _invalid("team_id", "Choose a team you are in.")
        wanted = fields["model_ids"]
        allowed = tx.rows(
            "select model_id from gateway.project_models where project_id = %s and model_id = any(%s)"
            " and (expires_at is null or expires_at > now())",
            [project, wanted],
        )
        if len(allowed) != len(wanted):
            raise _invalid("model_ids", "Choose models that this project may use.")
        now = datetime.now(UTC)
        if not replacing and not now + timedelta(minutes=5) <= fields["expires_at"] <= now + LONGEST:
            raise _invalid("expires_at", "Choose an end between five minutes and one year from now.")

    def _insert(self, tx: Transaction, org: UUID, actor: Actor, fields: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        key, prefix, last_four = new_key(self._region)
        owner = fields.get("service_account_id")
        row = tx.row(
            "insert into gateway.api_keys (organization_id, project_id, team_id, user_id, service_account_id, name,"
            " key_prefix, last_four, key_hash, allowed_ips, created_by, expires_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::cidr[], %s, %s) returning *",
            [
                org,
                fields["project_id"],
                fields.get("team_id"),
                None if owner else fields.get("user_id", actor.id),
                owner,
                fields["name"],
                prefix,
                last_four,
                fingerprint(key),
                fields["allowed_ips"],
                actor.id,
                fields["expires_at"],
            ],
        )
        assert row is not None
        for model in fields["model_ids"]:
            tx.execute(
                "insert into gateway.api_key_models (organization_id, api_key_id, model_id) values (%s, %s, %s)",
                [org, row["id"], model],
            )
        return key, _record(row, sorted(fields["model_ids"]))

    def create(self, org: UUID, actor: Actor, rights: Rights, fields: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        fields = {
            **fields,
            "model_ids": sorted(set(fields["model_ids"])),
            "allowed_ips": networks(fields["allowed_ips"]),
        }
        with self._db.change(org, actor) as tx:
            self._check(tx, rights, fields)
            member = tx.row(
                "select from tenancy.organization_members where user_id = %s and status = 'active'", [actor.id]
            )
            if fields.get("service_account_id") is None and member is None:
                # A platform owner may manage keys here without being a member, but has no keys of their own.
                raise ApiError(
                    403, "not_allowed", "Only members have keys of their own here. Make one for a service account."
                )
            key, record = self._insert(tx, org, actor, fields)
            tx.audit("api_key.create", "api_key", record["id"], after=record)
        return key, record

    def rotate(
        self, org: UUID, actor: Actor, rights: Rights, key_id: UUID, overlap_hours: int
    ) -> tuple[str, dict[str, Any]]:
        if not 1 <= overlap_hours <= LONGEST_OVERLAP_HOURS:
            raise _invalid("overlap_hours", f"Choose an overlap from 1 to {LONGEST_OVERLAP_HOURS} hours.")
        with self._db.change(org, actor) as tx:
            old = self._key(tx, rights, key_id, lock=True)
            if (
                old["revoked_at"] is not None
                or old["replaced_by"] is not None
                or old["expires_at"] <= datetime.now(UTC)
            ):
                raise KEY_STOPPED
            fields = {
                **{k: old[k] for k in ("project_id", "team_id", "user_id", "service_account_id", "name", "expires_at")},
                "allowed_ips": [str(n) for n in old["allowed_ips"]],
                "model_ids": self._models(tx, key_id),
            }
            self._check(tx, rights, fields, replacing=True)  # the project, team and models must still be usable
            key, record = self._insert(tx, org, actor, fields)
            ends = tx.row(
                "update gateway.api_keys set replaced_by = %s, expires_at = least(expires_at, now() + %s)"
                " where id = %s returning expires_at",
                [record["id"], timedelta(hours=overlap_hours), key_id],
            )
            assert ends is not None
            tx.audit("api_key.create", "api_key", record["id"], after=record, reason="Replaces an older key")
            tx.audit(
                "api_key.rotate",
                "api_key",
                key_id,
                before={"expires_at": old["expires_at"], "replaced_by": None},
                after={"expires_at": ends["expires_at"], "replaced_by": record["id"]},
            )
        return key, record

    def revoke(self, org: UUID, actor: Actor, rights: Rights, key_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            old = self._key(tx, rights, key_id, lock=True)
            if old["revoked_at"] is not None:
                raise KEY_STOPPED
            done = tx.row("update gateway.api_keys set revoked_at = now() where id = %s returning revoked_at", [key_id])
            assert done is not None
            tx.audit("api_key.revoke", "api_key", key_id, before={"revoked_at": None}, after=dict(done))
