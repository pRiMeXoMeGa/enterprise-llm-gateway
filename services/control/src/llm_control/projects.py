"""Projects, their teams and service accounts, and the workload identities that let applications sign in.

Everything runs with the admin website's login, one organization at a time, so row-level security never shows
another organization's rows. Every change is saved together with its audit entry.

Each method takes a scope: None for the whole organization, or the projects a project role is for. Anything of
another project is treated as missing: 404 at its own address, 422 when a body names it, as for one that does not
exist. So a project admin learns nothing of the other projects.

- A team moves to another project only while nothing names it there: no usage, key, budget, limit or invitation.
- Removing a team archives it and takes its people out. Its old usage stays with it.
- A service account is no person, so it can never sign in to the website. Removing it ends its workload identities.
- A workload identity names a token issuer that the region file lists, and the organization's own audience, so a
  token for one organization never works for another. Tokens are checked from step 1.18.
"""

from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, InUse, Taken, Transaction
from llm_control.permissions import NOT_FOUND
from llm_shared.errors import ApiError
from llm_shared.etag import require_match
from llm_shared.pages import Page, cursor_id, cursor_text, decode_cursor, page
from llm_shared.region import Region, token_issuer_allowed

type Scope = frozenset[UUID] | None

PROJECT_ARCHIVED = ApiError(
    409, "project_archived", "This project is archived, so nothing new goes into it.", param="project_id"
)
TEAM_ARCHIVED = ApiError(409, "team_archived", "This team is archived, so it takes nobody.", param="team_id")
TEAM_HAS_USAGE = ApiError(
    409,
    "team_has_usage",
    "This team has usage, keys, budgets, limits or invitations in its project, so it stays there.",
    param="project_id",
)
WORKLOAD_REGISTERED = ApiError(
    409, "workload_registered", "This workload already acts as a service account here.", param="subject"
)
ISSUER_NOT_ALLOWED = ApiError(
    422,
    "issuer_not_in_region_file",
    "Use the https address of a token issuer that this region's file lists, without a port, user or query.",
    param="issuer",
)


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


NO_PROJECT = _invalid("project_id", "There is no such project in this organization.")
NO_OWNER = _invalid("owner_id", "Choose an active person of this organization.")


def _name_taken(what: str) -> ApiError:
    return ApiError(409, "name_taken", f"Another {what} here already has this name.", param="name")


def _scope(scope: Scope) -> list[UUID] | None:
    """For %(scope)s in a query: None for every project, or the IDs of the projects in scope."""
    return None if scope is None else sorted(scope)


PROJECT_COLUMNS = (
    "name",
    "owner_id",
    "cost_centre",
    "environment",
    "status",
    "data_level",
    "content_logging",
    "content_retention_days",
    "on_mismatch",
    "default_max_output_tokens",
)


def _project_record(row: dict[str, Any], route_ids: list[UUID]) -> dict[str, Any]:
    keys = ("organization_id", "id", *PROJECT_COLUMNS, "created_at")
    return {**{k: row[k] for k in keys}, "route_ids": route_ids}


def _team_record(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("organization_id", "id", "project_id", "name", "status")}


def _account_record(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("organization_id", "id", "project_id", "name", "owner_id", "status", "created_at")}


def _workload_record(row: dict[str, Any]) -> dict[str, Any]:
    keys = ("organization_id", "id", "service_account_id", "issuer", "subject", "audience", "created_by")
    return {**{k: row[k] for k in keys}, "created_at": row["created_at"], "revoked_at": row["revoked_at"]}


def _after_id(cursor: str | None) -> str | None:
    last = decode_cursor(cursor, 1)
    return cursor_id(last[0]) if last else None


class Projects:
    def __init__(self, db: Database, region: Region, public_url: str) -> None:
        self._db = db
        self._issuers = region.token_issuer_hosts
        self._public_url = public_url.rstrip("/")

    def audience(self, org: UUID) -> str:
        """The audience every token for this organization must name: no other organization's token can be used here,
        and nobody can register another organization's workload."""
        return f"{self._public_url}/organizations/{org}"

    # Shared checks -------------------------------------------------------------------------------------------

    @staticmethod
    def _owner(tx: Transaction, user_id: UUID) -> None:
        if (
            tx.row("select from tenancy.organization_members where user_id = %s and status = 'active'", [user_id])
            is None
        ):
            raise NO_OWNER

    @staticmethod
    def _project_for_new(tx: Transaction, project_id: UUID, scope: Scope) -> None:
        """A project that something new goes into: in scope and not archived."""
        found = tx.row("select status from tenancy.projects where id = %s for share", [project_id])
        if found is None or (scope is not None and project_id not in scope):
            raise NO_PROJECT
        if found["status"] == "archived":
            raise PROJECT_ARCHIVED

    @staticmethod
    def _routes(tx: Transaction, route_ids: list[UUID]) -> list[UUID]:
        wanted = sorted(set(route_ids))
        # Routes of the whole organization: a route made for one project is not for another.
        found = tx.rows("select id from gateway.routes where id = any(%s) and project_id is null", [wanted])
        if len(found) != len(wanted):
            raise _invalid("route_ids", "Choose routes of this organization that every project may use.")
        return wanted

    # Projects ------------------------------------------------------------------------------------------------

    @staticmethod
    def _route_ids(tx: Transaction, project_id: UUID) -> list[UUID]:
        rows = tx.rows(
            "select route_id from gateway.project_routes where project_id = %s order by route_id", [project_id]
        )
        return [r["route_id"] for r in rows]

    def _project(self, tx: Transaction, project_id: UUID, scope: Scope, *, lock: bool = False) -> dict[str, Any]:
        query = (
            "select * from tenancy.projects where id = %s for update"
            if lock
            else "select * from tenancy.projects where id = %s"
        )
        row = tx.row(query, [project_id])
        if row is None or (scope is not None and project_id not in scope):
            raise NOT_FOUND
        return _project_record(row, self._route_ids(tx, project_id))

    def list_projects(
        self, org: UUID, actor: Actor, scope: Scope, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 2)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.projects where (%(scope)s::uuid[] is null or id = any(%(scope)s::uuid[]))"
                " and (%(name)s::text is null or (lower(name), id) > (%(name)s, %(id)s::uuid))"
                " order by lower(name), id limit %(limit)s",
                {
                    "scope": _scope(scope),
                    "name": cursor_text(last[0]) if last else None,
                    "id": cursor_id(last[1]) if last else None,
                    "limit": limit + 1,
                },
            )
            found = page(rows, limit, lambda r: [r["name"].lower(), str(r["id"])])
            items = [_project_record(r, self._route_ids(tx, r["id"])) for r in found.items]
        return Page(items, found.next_cursor)

    def project(self, org: UUID, actor: Actor, scope: Scope, project_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._project(tx, project_id, scope)

    def create_project(self, org: UUID, actor: Actor, fields: dict[str, Any], route_ids: list[UUID]) -> dict[str, Any]:
        """fields holds only checked names from PROJECT_COLUMNS: the database gives the rest their safe start."""
        names = [c for c in PROJECT_COLUMNS if c in fields]
        try:
            with self._db.change(org, actor) as tx:
                self._owner(tx, fields["owner_id"])
                routes = self._routes(tx, route_ids)
                row = tx.row(
                    f"insert into tenancy.projects (organization_id, {', '.join(names)})"  # noqa: S608  (fixed names)
                    f" values (%s, {', '.join(['%s'] * len(names))}) returning *",
                    [org, *(fields[c] for c in names)],
                )
                assert row is not None
                for route in routes:
                    tx.execute(
                        "insert into gateway.project_routes (organization_id, project_id, route_id)"
                        " values (%s, %s, %s)",
                        [org, row["id"], route],
                    )
                record = _project_record(row, routes)
                tx.audit("project.create", "project", row["id"], after=record)
        except Taken:
            raise _name_taken("project") from None
        return record

    def change_project(
        self, org: UUID, actor: Actor, scope: Scope, project_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        names = [c for c in PROJECT_COLUMNS if c in changes]
        try:
            with self._db.change(org, actor) as tx:
                before = self._project(tx, project_id, scope, lock=True)
                require_match(if_match, before)
                if "owner_id" in changes:
                    self._owner(tx, changes["owner_id"])
                row = tx.row(
                    f"update tenancy.projects set {', '.join(f'{c} = %s' for c in names)}"  # noqa: S608  (fixed names)
                    " where id = %s returning *",
                    [*(changes[c] for c in names), project_id],
                )
                assert row is not None
                after = _project_record(row, before["route_ids"])
                tx.audit(
                    "project.change",
                    "project",
                    project_id,
                    before={c: before[c] for c in names},
                    after={c: after[c] for c in names},
                )
        except Taken:
            raise _name_taken("project") from None
        return after

    # Teams ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _team(tx: Transaction, team_id: UUID, scope: Scope, *, lock: bool = False) -> dict[str, Any]:
        query = (
            "select * from tenancy.teams where id = %s for update"
            if lock
            else "select * from tenancy.teams where id = %s"
        )
        row = tx.row(query, [team_id])
        if row is None or (scope is not None and row["project_id"] not in scope):
            raise NOT_FOUND
        return _team_record(row)

    def list_teams(
        self, org: UUID, actor: Actor, scope: Scope, project_id: UUID | None, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.teams where (%(scope)s::uuid[] is null or project_id = any(%(scope)s::uuid[]))"
                " and (%(project)s::uuid is null or project_id = %(project)s)"
                " and (%(after)s::uuid is null or id > %(after)s::uuid) order by id limit %(limit)s",
                {"scope": _scope(scope), "project": project_id, "after": after, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_team_record(r) for r in found.items], found.next_cursor)

    def team(self, org: UUID, actor: Actor, scope: Scope, team_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._team(tx, team_id, scope)

    def create_team(
        self, org: UUID, actor: Actor, scope: Scope, project_id: UUID, name: str, status: str
    ) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                self._project_for_new(tx, project_id, scope)
                row = tx.row(
                    "insert into tenancy.teams (organization_id, project_id, name, status) values (%s, %s, %s, %s)"
                    " returning *",
                    [org, project_id, name, status],
                )
                assert row is not None
                record = _team_record(row)
                tx.audit("team.create", "team", row["id"], after=record)
        except Taken:
            raise _name_taken("team in this project") from None
        return record

    def change_team(
        self, org: UUID, actor: Actor, scope: Scope, team_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                before = self._team(tx, team_id, scope, lock=True)
                require_match(if_match, before)
                moving = changes.get("project_id", before["project_id"]) != before["project_id"]
                if moving:
                    self._project_for_new(tx, changes["project_id"], scope)
                    if tx.row("select from usage.requests where team_id = %s limit 1", [team_id]) is not None:
                        raise TEAM_HAS_USAGE
                new = {**before, **changes}
                row = tx.row(
                    "update tenancy.teams set project_id = %s, name = %s, status = %s where id = %s returning *",
                    [new["project_id"], new["name"], new["status"], team_id],
                )
                assert row is not None
                after = _team_record(row)
                if after["status"] == "archived" and before["status"] != "archived":
                    self._withdraw_invitations(tx, team_id)
                tx.audit(
                    "team.change",
                    "team",
                    team_id,
                    before={k: before[k] for k in changes},
                    after={k: after[k] for k in changes},
                )
        except Taken:
            raise _name_taken("team in this project") from None
        except InUse:
            raise TEAM_HAS_USAGE from None  # a key, budget, limit or invitation names the team in its project
        return after

    @staticmethod
    def _withdraw_invitations(tx: Transaction, team_id: UUID) -> None:
        """An archived team takes nobody, also not through an invitation sent before."""
        for row in tx.rows(
            "update tenancy.invitations set cancelled_at = now() where team_id = %s"
            " and accepted_at is null and cancelled_at is null returning id, cancelled_at",
            [team_id],
        ):
            tx.audit(
                "invitation.remove",
                "invitation",
                row["id"],
                after={"cancelled_at": row["cancelled_at"]},
                reason="Its team was archived",
            )

    def remove_team(self, org: UUID, actor: Actor, scope: Scope, team_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            before = self._team(tx, team_id, scope, lock=True)
            people = tx.rows("select user_id from tenancy.team_members where team_id = %s order by user_id", [team_id])
            tx.execute("delete from tenancy.team_members where team_id = %s", [team_id])
            tx.execute("update tenancy.teams set status = 'archived' where id = %s", [team_id])
            self._withdraw_invitations(tx, team_id)
            tx.audit(
                "team.remove",
                "team",
                team_id,
                before={"status": before["status"], "members": [str(p["user_id"]) for p in people]},
                after={"status": "archived", "members": []},
            )

    def list_team_members(
        self, org: UUID, actor: Actor, scope: Scope, team_id: UUID, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            self._team(tx, team_id, scope)
            rows = tx.rows(
                "select organization_id, team_id, user_id, is_lead from tenancy.team_members where team_id = %s"
                " and (%s::uuid is null or user_id > %s::uuid) order by user_id limit %s",
                [team_id, after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["user_id"])])
        return Page(found.items, found.next_cursor)

    def replace_team_members(
        self, org: UUID, actor: Actor, scope: Scope, team_id: UUID, members: list[tuple[UUID, bool]]
    ) -> None:
        wanted = dict(members)
        if len(wanted) != len(members):
            raise _invalid("user_id", "Name each person once.")
        with self._db.change(org, actor) as tx:
            team = self._team(tx, team_id, scope, lock=True)
            if team["status"] == "archived":
                raise TEAM_ARCHIVED
            known = tx.rows(
                # Locked: a removal saved meanwhile is waited for and then seen, so nobody removed stays in a team.
                "select user_id from tenancy.organization_members where user_id = any(%s)"
                " and status in ('active', 'waiting') for share",
                [list(wanted)],
            )
            if len(known) != len(wanted):
                raise _invalid("user_id", "Choose active or waiting people of this organization.")
            before = tx.rows(
                "select user_id, is_lead from tenancy.team_members where team_id = %s order by user_id", [team_id]
            )
            tx.execute("delete from tenancy.team_members where team_id = %s", [team_id])
            for user_id, is_lead in sorted(wanted.items()):
                tx.execute(
                    "insert into tenancy.team_members (organization_id, team_id, user_id, is_lead)"
                    " values (%s, %s, %s, %s)",
                    [org, team_id, user_id, is_lead],
                )
            tx.audit(
                "team.replace_members",
                "team",
                team_id,
                before=[{"user_id": str(r["user_id"]), "is_lead": r["is_lead"]} for r in before],
                after=[{"user_id": str(u), "is_lead": lead} for u, lead in sorted(wanted.items())],
            )

    # Service accounts ----------------------------------------------------------------------------------------

    @staticmethod
    def _account(tx: Transaction, account_id: UUID, scope: Scope, *, lock: bool = False) -> dict[str, Any]:
        """A service account that was not removed: a removed one is gone, as for a person."""
        query = (
            "select * from tenancy.service_accounts where id = %s and status <> 'removed' for update"
            if lock
            else "select * from tenancy.service_accounts where id = %s and status <> 'removed'"
        )
        row = tx.row(query, [account_id])
        if row is None or (scope is not None and row["project_id"] not in scope):
            raise NOT_FOUND
        return _account_record(row)

    def list_service_accounts(
        self, org: UUID, actor: Actor, scope: Scope, project_id: UUID | None, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from tenancy.service_accounts where status <> 'removed'"
                " and (%(scope)s::uuid[] is null or project_id = any(%(scope)s::uuid[]))"
                " and (%(project)s::uuid is null or project_id = %(project)s)"
                " and (%(after)s::uuid is null or id > %(after)s::uuid) order by id limit %(limit)s",
                {"scope": _scope(scope), "project": project_id, "after": after, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_account_record(r) for r in found.items], found.next_cursor)

    def service_account(self, org: UUID, actor: Actor, scope: Scope, account_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._account(tx, account_id, scope)

    def create_service_account(
        self, org: UUID, actor: Actor, scope: Scope, project_id: UUID, name: str, owner_id: UUID, status: str
    ) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                self._project_for_new(tx, project_id, scope)
                self._owner(tx, owner_id)
                row = tx.row(
                    "insert into tenancy.service_accounts (organization_id, project_id, name, owner_id, status)"
                    " values (%s, %s, %s, %s, %s) returning *",
                    [org, project_id, name, owner_id, status],
                )
                assert row is not None
                record = _account_record(row)
                tx.audit("service_account.create", "service_account", row["id"], after=record)
        except Taken:
            raise _name_taken("service account in this project") from None
        return record

    @staticmethod
    def _end_workloads(tx: Transaction, account_id: UUID) -> list[str]:
        ended = tx.rows(
            "update tenancy.workload_identities set revoked_at = now() where service_account_id = %s"
            " and revoked_at is null returning id",
            [account_id],
        )
        return sorted(str(r["id"]) for r in ended)

    def change_service_account(
        self, org: UUID, actor: Actor, scope: Scope, account_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                before = self._account(tx, account_id, scope, lock=True)
                require_match(if_match, before)
                if changes.get("project_id", before["project_id"]) != before["project_id"]:
                    self._project_for_new(tx, changes["project_id"], scope)
                if "owner_id" in changes:
                    self._owner(tx, changes["owner_id"])
                new = {**before, **changes}
                row = tx.row(
                    "update tenancy.service_accounts set project_id = %s, name = %s, owner_id = %s, status = %s"
                    " where id = %s returning *",
                    [new["project_id"], new["name"], new["owner_id"], new["status"], account_id],
                )
                assert row is not None
                after = _account_record(row)
                ended = self._end_workloads(tx, account_id) if after["status"] == "removed" else []
                tx.audit(
                    "service_account.remove" if after["status"] == "removed" else "service_account.change",
                    "service_account",
                    account_id,
                    before={k: before[k] for k in changes},
                    after={**{k: after[k] for k in changes}, **({"workload_identities_ended": ended} if ended else {})},
                )
        except Taken:
            raise _name_taken("service account in this project") from None
        return after

    def remove_service_account(self, org: UUID, actor: Actor, scope: Scope, account_id: UUID) -> None:
        with self._db.change(org, actor) as tx:
            before = self._account(tx, account_id, scope, lock=True)
            tx.execute("update tenancy.service_accounts set status = 'removed' where id = %s", [account_id])
            ended = self._end_workloads(tx, account_id)
            tx.audit(
                "service_account.remove",
                "service_account",
                account_id,
                before={"status": before["status"]},
                after={"status": "removed", "workload_identities_ended": ended},
            )

    # Workload identities -------------------------------------------------------------------------------------

    def list_workload_identities(
        self, org: UUID, actor: Actor, scope: Scope, account_id: UUID, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            self._account(tx, account_id, scope)
            rows = tx.rows(
                "select * from tenancy.workload_identities where service_account_id = %s"
                " and (%s::uuid is null or id > %s::uuid) order by id limit %s",
                [account_id, after, after, limit + 1],
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_workload_record(r) for r in found.items], found.next_cursor)

    def create_workload_identity(
        self, org: UUID, actor: Actor, scope: Scope, account_id: UUID, issuer: str, subject: str, audience: str | None
    ) -> dict[str, Any]:
        ours = self.audience(org)
        if audience is not None and audience != ours:
            raise _invalid("audience", f"Leave the audience out, or use this organization's own: {ours}")
        try:
            with self._db.change(org, actor) as tx:
                self._account(tx, account_id, scope, lock=True)
                if not token_issuer_allowed(issuer, self._issuers):
                    raise ISSUER_NOT_ALLOWED
                row = tx.row(
                    "insert into tenancy.workload_identities"
                    " (organization_id, service_account_id, issuer, subject, audience, created_by)"
                    " values (%s, %s, %s, %s, %s, %s) returning *",
                    [org, account_id, issuer, subject, ours, actor.id],
                )
                assert row is not None
                record = _workload_record(row)
                tx.audit("workload_identity.create", "workload_identity", row["id"], after=record)
        except Taken:
            raise WORKLOAD_REGISTERED from None
        return record

    def remove_workload_identity(
        self, org: UUID, actor: Actor, scope: Scope, account_id: UUID, workload_id: UUID
    ) -> None:
        with self._db.change(org, actor) as tx:
            self._account(tx, account_id, scope, lock=True)
            row = tx.row(
                "update tenancy.workload_identities set revoked_at = now() where id = %s and service_account_id = %s"
                " and revoked_at is null returning revoked_at",
                [workload_id, account_id],
            )
            if row is None:
                raise NOT_FOUND
            tx.audit(
                "workload_identity.remove", "workload_identity", workload_id, after={"revoked_at": row["revoked_at"]}
            )
