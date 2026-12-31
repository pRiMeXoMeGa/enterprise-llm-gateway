"""One organization: its settings, its people, their roles, and its invitations.

Everything runs with the admin website's login, one organization at a time, so row-level security never shows
another organization's rows. Every change is saved together with its audit entry.

- Nobody gives a role with more rights than their own, by role or by invitation. The one exception is the
  Prompt reader role, which no other role holds: an organization admin may give it to someone else, with a
  reason and an end date at most 30 days ahead.
- Project admins and developers are given their role for one project.
- An organization always keeps one organization admin: the last one cannot be removed, suspended or lose the role.
- Removing a person ends their roles here and keeps their own account, so they can be invited again.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import available_timezones

from llm_control.database import Actor, Database, InUse, Taken, Transaction
from llm_control.invitations import invite
from llm_control.invitations import record as invitation_record
from llm_control.organizations import organization_record
from llm_control.permissions import NOT_FOUND, ROLE_ABOVE_YOURS
from llm_control.projects import PROJECT_ARCHIVED, TEAM_ARCHIVED
from llm_shared.errors import ApiError
from llm_shared.etag import require_match
from llm_shared.pages import Page, cursor_id, cursor_text, decode_cursor, page

PROMPT_READER = "prompt_reader"
PROMPT_READING_AT_MOST = timedelta(days=30)
PROJECT_ROLES = frozenset({"project_admin", "developer"})

LAST_ADMIN = ApiError(
    409,
    "last_admin",
    "This is the last organization admin. Give the role to someone else first.",
)
NOT_FOR_YOURSELF = ApiError(403, "not_for_yourself", "Someone else must give you this role.", param="user_id")
ROLE_GIVEN = ApiError(409, "role_given", "This person already has this role here.", param="role_code")


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


@dataclass(frozen=True)
class Giver:
    """Who gives a role: what they may do, so nobody gives more."""

    actor: Actor
    permissions: frozenset[str]


@dataclass(frozen=True)
class NewRole:
    user_id: UUID
    role_code: str
    project_id: UUID | None = None
    expires_at: datetime | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Invited:
    record: dict[str, Any]
    token: str  # for the mail


def _role_record(row: dict[str, Any]) -> dict[str, Any]:
    keys = ("organization_id", "id", "user_id", "role_code", "project_id", "granted_by", "granted_at")
    return {**{k: row[k] for k in keys}, "expires_at": row["expires_at"], "from_microsoft": row["from_microsoft"]}


def _member_record(row: dict[str, Any], roles: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "organization_id": row["organization_id"],
        "user_id": row["user_id"],
        "status": row["status"],
        "joined_at": row["joined_at"],
        "display_name": row["display_name"],
        "contact_email": str(row["contact_email"]),
        "last_seen_at": row["last_seen_at"],
        "roles": roles,
    }


MEMBERS = (
    "select m.*, u.display_name, u.contact_email, u.last_seen_at from tenancy.organization_members m"
    " join identity.users u on u.id = m.user_id"
)

# An organization admin role that never ends: only such a role keeps an organization going, as a role with an
# end date would leave it without an admin once it runs out. %(org)s and %(user)s.
LASTING_ADMIN = (
    "select from tenancy.role_assignments r join tenancy.organization_members m"
    " on m.organization_id = r.organization_id and m.user_id = r.user_id"
    " where r.organization_id = %(org)s and r.role_code = 'organization_admin' and r.project_id is null"
    " and r.expires_at is null and m.status = 'active'"
)


def keeps_an_admin_without(tx: Transaction, org: UUID, leaving: UUID) -> bool:
    """Whether the organization still has a lasting admin if this person is no longer one."""
    tx.execute("select pg_advisory_xact_lock(hashtextextended('organization_admins:' || %s, 0))", [str(org)])
    found = tx.row(
        "select exists (" + LASTING_ADMIN + " and r.user_id = %(user)s) as leaving,"
        " exists (" + LASTING_ADMIN + " and r.user_id <> %(user)s) as others",
        {"org": org, "user": leaving},
    )
    assert found is not None
    return not found["leaving"] or found["others"]


def clear_ran_out(tx: Transaction, org: UUID, user_id: UUID, role_code: str, project_id: UUID | None) -> None:
    """A role that ran out gives nothing, so it must not stand in the way of the same role given again."""
    tx.execute(
        "delete from tenancy.role_assignments where organization_id = %s and user_id = %s and role_code = %s"
        " and project_id is not distinct from %s and expires_at <= now()",
        [org, user_id, role_code, project_id],
    )


class People:
    def __init__(
        self, db: Database, end_sessions: Callable[[UUID, Actor, UUID, Literal["admin", "suspended"]], int]
    ) -> None:
        self._db = db
        self._end_sessions = end_sessions  # with the sign-in login: sessions belong to the person

    # The organization ----------------------------------------------------------------------------------------

    def organization(self, org: UUID, actor: Actor) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            row = tx.row("select * from tenancy.organizations where id = %s", [org])
        if row is None:
            raise NOT_FOUND
        return organization_record(row)

    def change_organization(
        self, org: UUID, actor: Actor, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        if "time_zone" in changes and changes["time_zone"] not in available_timezones():
            raise _invalid("time_zone", "Use a time zone name such as Asia/Dubai.")
        with self._db.change(org, actor) as tx:
            old = tx.row("select * from tenancy.organizations where id = %s for update", [org])
            if old is None:
                raise NOT_FOUND
            before = organization_record(old)
            require_match(if_match, before)
            row = tx.row(
                "update tenancy.organizations set name = %(name)s, display_currency = %(display_currency)s,"
                " time_zone = %(time_zone)s, default_language = %(default_language)s,"
                " usage_retention_months = %(usage_retention_months)s, allow_email_sign_in = %(allow_email_sign_in)s,"
                " require_second_factor = %(require_second_factor)s where id = %(id)s returning *",
                {**before, **changes, "id": org},
            )
            assert row is not None
            after = organization_record(row)
            tx.audit(
                "organization.change",
                "organization",
                org,
                before={k: before[k] for k in changes},
                after={k: after[k] for k in changes},
            )
        return after

    # People --------------------------------------------------------------------------------------------------

    def _roles_of(self, tx: Transaction, user_ids: list[UUID]) -> dict[UUID, list[dict[str, Any]]]:
        found: dict[UUID, list[dict[str, Any]]] = {u: [] for u in user_ids}
        for r in tx.rows(
            "select * from tenancy.role_assignments where user_id = any(%s) order by role_code, project_id",
            [user_ids],
        ):
            found[r["user_id"]].append(_role_record(r))
        return found

    def list_members(
        self,
        org: UUID,
        actor: Actor,
        limit: int,
        cursor: str | None,
        search: str | None = None,
        status: str | None = None,
        inactive_days: int | None = None,
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 2)
        words = f"%{search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%" if search else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                MEMBERS + " where m.status <> 'removed' and (%(status)s::text is null or m.status = %(status)s)"
                " and (%(words)s::text is null or u.display_name ilike %(words)s or u.contact_email ilike %(words)s)"
                " and (%(days)s::int is null or u.last_seen_at is null"
                "      or u.last_seen_at < now() - make_interval(days => %(days)s))"
                " and (%(name)s::text is null or (lower(u.display_name), m.user_id) > (%(name)s, %(user)s::uuid))"
                " order by lower(u.display_name), m.user_id limit %(limit)s",
                {
                    "status": status,
                    "words": words,
                    "days": inactive_days,
                    "name": cursor_text(last[0]) if last else None,
                    "user": cursor_id(last[1]) if last else None,
                    "limit": limit + 1,
                },
            )
            found = page(rows, limit, lambda r: [r["display_name"].lower(), str(r["user_id"])])
            roles = self._roles_of(tx, [r["user_id"] for r in found.items])
        return Page([_member_record(r, roles[r["user_id"]]) for r in found.items], found.next_cursor)

    def member_names(
        self, org: UUID, actor: Actor, limit: int, cursor: str | None, search: str | None = None
    ) -> Page[dict[str, Any]]:
        """Active people, with only their name and address: enough to choose someone, and nothing more."""
        last = decode_cursor(cursor, 2)
        words = f"%{search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%" if search else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                MEMBERS + " where m.status = 'active'"
                " and (%(words)s::text is null or u.display_name ilike %(words)s or u.contact_email ilike %(words)s)"
                " and (%(name)s::text is null or (lower(u.display_name), m.user_id) > (%(name)s, %(user)s::uuid))"
                " order by lower(u.display_name), m.user_id limit %(limit)s",
                {
                    "words": words,
                    "name": cursor_text(last[0]) if last else None,
                    "user": cursor_id(last[1]) if last else None,
                    "limit": limit + 1,
                },
            )
        found = page(rows, limit, lambda r: [r["display_name"].lower(), str(r["user_id"])])
        return Page(
            [
                {"user_id": r["user_id"], "display_name": r["display_name"], "contact_email": str(r["contact_email"])}
                for r in found.items
            ],
            found.next_cursor,
        )

    def _member(self, tx: Transaction, user_id: UUID, *, lock: bool = False) -> dict[str, Any]:
        row = tx.row(
            MEMBERS + " where m.user_id = %s and m.status <> 'removed'" + (" for update of m" if lock else ""),
            [user_id],
        )
        if row is None:
            raise NOT_FOUND
        return _member_record(row, self._roles_of(tx, [user_id])[user_id])

    def member(self, org: UUID, actor: Actor, user_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._member(tx, user_id)

    @staticmethod
    def _keep_an_admin(tx: Transaction, org: UUID, leaving: UUID) -> None:
        """Refuses a change that would leave the organization without a lasting organization admin."""
        if not keeps_an_admin_without(tx, org, leaving):
            raise LAST_ADMIN

    def change_member(
        self, org: UUID, actor: Actor, user_id: UUID, if_match: str | None, status: Literal["active", "suspended"]
    ) -> dict[str, Any]:
        with self._db.change(org, actor) as tx:
            old = self._member(tx, user_id, lock=True)
            require_match(if_match, old)
            if status == "suspended" and old["status"] != "suspended":
                self._keep_an_admin(tx, org, user_id)
            tx.execute("update tenancy.organization_members set status = %s where user_id = %s", [status, user_id])
            new = self._member(tx, user_id)
            tx.audit("member.change", "user", user_id, before={"status": old["status"]}, after={"status": status})
        if status == "suspended" and old["status"] != "suspended":
            self._end_sessions(user_id, actor, org, "suspended")
        return new

    def remove_member(self, org: UUID, actor: Actor, user_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            old = self._member(tx, user_id, lock=True)
            self._keep_an_admin(tx, org, user_id)
            tx.execute("delete from tenancy.role_assignments where user_id = %s", [user_id])
            tx.execute("delete from tenancy.team_members where user_id = %s", [user_id])
            tx.execute("update tenancy.organization_members set status = 'removed' where user_id = %s", [user_id])
            tx.audit(
                "member.remove",
                "user",
                user_id,
                before={"status": old["status"], "roles": [r["role_code"] for r in old["roles"]]},
                after={"status": "removed"},
            )

    def end_member_sessions(self, org: UUID, actor: Actor, user_id: UUID) -> None:
        with self._db.read(org, actor) as tx:
            self._member(tx, user_id)  # only for a person of this organization
        self._end_sessions(user_id, actor, org, "admin")

    # Roles ---------------------------------------------------------------------------------------------------

    def list_roles(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = cursor_id(last[0]) if last else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.role_assignments where (%s::uuid is null or id > %s::uuid) order by id limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_role_record(r) for r in found.items], found.next_cursor)

    @staticmethod
    def _may_give(tx: Transaction, giver: Giver, role: NewRole) -> None:
        if role.role_code == PROMPT_READER:
            # The one role nobody else holds: only an organization admin gives it, to someone else, for a while.
            # A platform owner is not one, unless a member with that role: owners see totals, never prompts.
            admin = tx.row(
                "select from tenancy.role_assignments r join tenancy.organization_members m"
                " on m.organization_id = r.organization_id and m.user_id = r.user_id"
                " where r.user_id = %s and r.role_code = 'organization_admin' and r.project_id is null"
                " and (r.expires_at is null or r.expires_at > now()) and m.status = 'active'",
                [giver.actor.id],
            )
            if admin is None:
                raise ROLE_ABOVE_YOURS
            if role.user_id == giver.actor.id:
                raise NOT_FOR_YOURSELF
            if not role.reason:
                raise _invalid("reason", "Say why this person needs to read prompts. It is saved in the audit log.")
            ends = role.expires_at
            if ends is None or ends > datetime.now(UTC) + PROMPT_READING_AT_MOST:
                raise _invalid("expires_at", "Prompt reading needs an end date at most 30 days ahead.")
            return
        rights = {
            r["permission"]
            for r in tx.rows("select permission from tenancy.role_permissions where role_code = %s", [role.role_code])
        }
        if not rights <= giver.permissions:
            raise ROLE_ABOVE_YOURS

    @staticmethod
    def _check_scope(role_code: str, project_id: UUID | None) -> None:
        if role_code in PROJECT_ROLES and project_id is None:
            raise _invalid("project_id", "Project admins and developers are given their role for one project.")
        if role_code not in PROJECT_ROLES and project_id is not None:
            raise _invalid("project_id", "This role is for the whole organization. Leave project_id out.")

    def give_role(self, org: UUID, giver: Giver, role: NewRole) -> dict[str, Any]:
        self._check_scope(role.role_code, role.project_id)
        if role.expires_at is not None and role.expires_at <= datetime.now(UTC):
            raise _invalid("expires_at", "The end date must be in the future.")
        try:
            with self._db.change(org, giver.actor) as tx:
                self._may_give(tx, giver, role)
                member = tx.row(
                    "select status from tenancy.organization_members where user_id = %s and status <> 'removed'",
                    [role.user_id],
                )
                if member is None:
                    raise NOT_FOUND
                clear_ran_out(tx, org, role.user_id, role.role_code, role.project_id)
                row = tx.row(
                    "insert into tenancy.role_assignments"
                    " (organization_id, user_id, role_code, project_id, granted_by, expires_at)"
                    " values (%s, %s, %s, %s, %s, %s) returning *",
                    [org, role.user_id, role.role_code, role.project_id, giver.actor.id, role.expires_at],
                )
                assert row is not None
                record = _role_record(row)
                tx.audit("role.give", "role_assignment", row["id"], after=record, reason=role.reason)
        except Taken:
            raise ROLE_GIVEN from None
        except InUse:
            raise _invalid("project_id", "There is no such project in this organization.") from None
        return record

    def take_role(self, org: UUID, actor: Actor, assignment_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            old = tx.row("select * from tenancy.role_assignments where id = %s for update", [assignment_id])
            if old is None:
                raise NOT_FOUND
            lasting = old["expires_at"] is None
            if old["role_code"] == "organization_admin" and old["project_id"] is None and lasting:
                self._keep_an_admin(tx, org, old["user_id"])
            tx.execute("delete from tenancy.role_assignments where id = %s", [assignment_id])
            tx.audit("role.take", "role_assignment", assignment_id, before=_role_record(old))

    # Invitations ---------------------------------------------------------------------------------------------

    def list_invitations(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        after = cursor_id(last[0]) if last else None
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.invitations where (%s::uuid is null or id > %s::uuid) order by id limit %s",
                [after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([invitation_record(r) for r in found.items], found.next_cursor)

    def invite(
        self,
        org: UUID,
        giver: Giver,
        emails: list[str],
        role_code: str,
        project_id: UUID | None,
        team_id: UUID | None,
    ) -> tuple[str, list[Invited]]:
        """The organization's name, for the mails, and one invitation for each address."""
        self._check_scope(role_code, project_id)
        if team_id is not None and project_id is None:
            raise _invalid("team_id", "A team belongs to a project: give project_id too.")
        if role_code == PROMPT_READER:
            raise _invalid("role_code", "Prompt reading is given for a while to a member, never by invitation.")
        assert giver.actor.id is not None
        try:
            with self._db.change(org, giver.actor) as tx:
                self._may_give(tx, giver, NewRole(giver.actor.id, role_code, project_id))
                self._open_for_newcomers(tx, project_id, team_id)
                name = tx.row("select name from tenancy.organizations where id = %s", [org])
                assert name is not None
                made = []
                for email in dict.fromkeys(e.lower() for e in emails):
                    row, token = invite(tx, org, email, role_code, giver.actor.id, project_id, team_id)
                    record = invitation_record(row)
                    tx.audit("invitation.create", "invitation", row["id"], after=record)
                    made.append(Invited(record, token))
        except InUse:
            raise _invalid("project_id", "There is no such project or team in this organization.") from None
        return name["name"], made

    @staticmethod
    def _open_for_newcomers(tx: Transaction, project_id: UUID | None, team_id: UUID | None) -> None:
        """Nobody is invited into an archived project or team. The rows stay locked until the invitations are saved,
        so a team archived at the same moment withdraws them (projects.py)."""
        if project_id is not None:
            project = tx.row("select status from tenancy.projects where id = %s for share", [project_id])
            if project is not None and project["status"] == "archived":
                raise PROJECT_ARCHIVED
        if team_id is not None:
            team = tx.row("select status from tenancy.teams where id = %s for share", [team_id])
            if team is not None and team["status"] == "archived":
                raise TEAM_ARCHIVED

    def remove_invitation(self, org: UUID, actor: Actor, invitation_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            row = tx.row(
                "update tenancy.invitations set cancelled_at = now() where id = %s"
                " and accepted_at is null and cancelled_at is null returning *",
                [invitation_id],
            )
            if row is None:
                raise NOT_FOUND
            tx.audit("invitation.remove", "invitation", invitation_id, after={"cancelled_at": row["cancelled_at"]})
