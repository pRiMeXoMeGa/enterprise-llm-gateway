"""What a signed-in person reads and changes about themselves: their profile, organizations and permissions.

Permissions come from the person's roles. A role given for the whole organization adds to `permissions`, one
given for a single project adds to `project_permissions` for that project. Roles that have run out count for nothing.
"""

from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database
from llm_shared.errors import ApiError

USER_FIELDS = (
    "id, display_name, contact_email, status, time_zone, language, release_notes_email, created_at, last_seen_at"
)
CHANGEABLE = ("display_name", "time_zone", "language", "release_notes_email")


class MyAccount:
    def __init__(self, db: Database) -> None:
        self._db = db

    def show(self, user_id: UUID, session_id: UUID) -> dict[str, Any]:
        with self._db.region_wide("me.read", Actor("user", user_id, session_id=session_id)) as tx:
            user = tx.row(f"select {USER_FIELDS} from identity.users where id = %s", [user_id])  # noqa: S608
            if user is None:
                raise ApiError(401, "not_signed_in", "Sign in first.")
            organizations = tx.rows(
                "select o.id, o.name from tenancy.organization_members m"
                " join tenancy.organizations o on o.id = m.organization_id"
                " where m.user_id = %s and m.status = 'active' and o.status = 'active' order by o.name, o.id",
                [user_id],
            )
            granted = tx.rows(
                "select distinct a.organization_id, a.project_id, p.permission from tenancy.role_assignments a"
                " join tenancy.role_permissions p on p.role_code = a.role_code"
                " where a.user_id = %s and (a.expires_at is null or a.expires_at > now())",
                [user_id],
            )
        shown = []
        for org in organizations:
            mine = [g for g in granted if g["organization_id"] == org["id"]]
            per_project: dict[str, list[str]] = {}
            for g in mine:
                if g["project_id"] is not None:
                    per_project.setdefault(str(g["project_id"]), []).append(g["permission"])
            shown.append(
                {
                    "id": org["id"],
                    "name": org["name"],
                    "permissions": sorted(g["permission"] for g in mine if g["project_id"] is None),
                    "project_permissions": {k: sorted(v) for k, v in per_project.items()},
                }
            )
        return {"user": user, "organizations": shown}

    def change(self, user_id: UUID, session_id: UUID, ip: str, changes: dict[str, Any]) -> dict[str, Any]:
        """changes holds only checked fields from CHANGEABLE. The audit entry keeps the values before and after."""
        fields = [f for f in CHANGEABLE if f in changes]
        assert fields, "the API refuses an empty change"
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.change", actor, writable=True) as tx:
            before = tx.row(
                f"select {', '.join(fields)} from identity.users where id = %s for update",  # noqa: S608  (fixed names)
                [user_id],
            )
            if before is None:
                raise ApiError(401, "not_signed_in", "Sign in first.")
            user = tx.row(
                f"update identity.users set {', '.join(f'{f} = %s' for f in fields)} where id = %s"  # noqa: S608
                f" returning {USER_FIELDS}",
                [*(changes[f] for f in fields), user_id],
            )
            assert user is not None
            tx.audit("me.change", "user", user_id, before=before, after={f: user[f] for f in fields})
        return user

    def login_email(self, user_id: UUID, session_id: UUID) -> str | None:
        """The address the person signs in with, or None when they sign in only with Microsoft."""
        with self._db.region_wide("me.read", Actor("user", user_id, session_id=session_id)) as tx:
            found = tx.row("select login_email from identity.password_logins where user_id = %s", [user_id])
        return str(found["login_email"]) if found else None
