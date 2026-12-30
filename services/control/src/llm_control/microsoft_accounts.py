"""People who sign in with Microsoft: the work inside the database, with the sign-in login.

- Only a tenant that an active organization approved may sign in. Each tenant belongs to one organization.
- A person is found by tenant ID and object ID. An email address never joins two accounts, so the same address
  with another object ID is another person.
- At the first sign-in, the person is created and joins the organization, if the organization allows it.
  Otherwise someone signed in links Microsoft to their own account first (link).
- At every sign-in, the roles from the organization's role links follow the person's Entra roles: added, and
  removed once Entra no longer gives them. Roles given by a person in this product are never touched.
- Microsoft's own second step counts as ours when its token says one was used. Otherwise someone with an
  authenticator app here still enters a code.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.invitations import join
from llm_control.microsoft import MicrosoftPerson
from llm_control.people import keeps_an_admin_without
from llm_control.second_steps import has_second_step
from llm_control.sessions import Opened, SessionLimits, open_session
from llm_shared.errors import ApiError

TENANT_NOT_APPROVED = ApiError(
    403, "tenant_not_approved", "Your company's Microsoft account is not set up here. Ask your administrator."
)
NO_ACCOUNT = ApiError(
    403,
    "no_account",
    "There is no account for you here yet. Ask your administrator for an invitation, or sign in another way and"
    " link Microsoft to your account.",
)
SUSPENDED = ApiError(403, "account_suspended", "This account is suspended. Ask your administrator.")
ALREADY_LINKED = ApiError(409, "already_linked", "This Microsoft account is already linked to another account here.")
NO_EMAIL = ApiError(
    403, "microsoft_refused", "Microsoft did not give an email address for you, so no account can be created."
)


@dataclass(frozen=True)
class CodeNeeded:
    """Microsoft did not say a second step was used, and the person has an app here: no session until a code."""

    user_id: UUID


def _tenant(tx: Transaction, tenant_id: UUID) -> dict[str, object] | None:
    return tx.row(
        "select t.organization_id, t.create_users_on_first_sign_in from tenancy.microsoft_tenants t"
        " join tenancy.organizations g on g.id = t.organization_id"
        " where t.tenant_id = %s and t.approved_at is not null and g.status = 'active'",
        [tenant_id],
    )


def _vouched_invitation(tx: Transaction, organization_id: UUID, email: str) -> dict[str, Any] | None:
    """An open invitation of the tenant's own organization, for an address at a domain that it proved. Microsoft
    does not confirm every address, so the organization's proof of the domain stands in for that."""
    return tx.row(
        "select i.* from tenancy.invitations i join tenancy.organizations g on g.id = i.organization_id"
        " join tenancy.organization_domains d on d.organization_id = i.organization_id and d.verified_at is not null"
        " and d.domain = split_part(i.email, '@', 2)"
        " where i.organization_id = %s and i.email = %s and i.accepted_at is null and i.cancelled_at is null"
        " and i.expires_at > now() and g.status = 'active' order by i.expires_at desc limit 1 for update of i",
        [organization_id, email],
    )


def _lock_identity(tx: Transaction, person: MicrosoftPerson) -> None:
    """Two first sign-ins of one person at once wait for each other, so there is never a second account."""
    tx.execute(
        "select pg_advisory_xact_lock(hashtextextended('microsoft:' || %s || ':' || %s, 0))",
        [str(person.tenant_id), str(person.object_id)],
    )


def sync_roles(tx: Transaction, organization_id: UUID, user_id: UUID, person: MicrosoftPerson) -> dict[str, list[str]]:
    """The roles from role links follow the token. Returns what changed, for the audit entry."""
    wanted = {
        r["role_code"]
        for r in tx.rows(
            "select role_code from tenancy.microsoft_role_mappings"
            " where organization_id = %s and tenant_id = %s and entra_role = any(%s)",
            [organization_id, person.tenant_id, sorted(person.roles)],
        )
    }
    held = {
        r["role_code"]
        for r in tx.rows(
            "select role_code from tenancy.role_assignments"
            " where organization_id = %s and user_id = %s and from_microsoft and project_id is null",
            [organization_id, user_id],
        )
    }
    # A role that ran out gives nothing, so it must not stand in the way of the same role from Microsoft.
    if wanted - held:
        tx.execute(
            "delete from tenancy.role_assignments where organization_id = %s and user_id = %s and project_id is null"
            " and role_code = any(%s) and expires_at <= now()",
            [organization_id, user_id, sorted(wanted - held)],
        )
    added = []
    for role in sorted(wanted - held):
        # A role given by a person that still works already counts: the same role is not added twice.
        if tx.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, from_microsoft)"
            " values (%s, %s, %s, true) on conflict do nothing",
            [organization_id, user_id, role],
        ):
            added.append(role)
    removed = sorted(held - wanted)
    # Entra may take away the last lasting organization admin by mistake. That one stays until a person decides.
    if "organization_admin" in removed and not keeps_an_admin_without(tx, organization_id, user_id):
        removed.remove("organization_admin")
    if removed:
        tx.execute(
            "delete from tenancy.role_assignments where organization_id = %s and user_id = %s and from_microsoft"
            " and project_id is null and role_code = any(%s)",
            [organization_id, user_id, removed],
        )
    return {"added": added, "removed": removed}


class MicrosoftAccounts:
    def __init__(self, db: Database, limits: SessionLimits) -> None:
        self._db = db
        self._limits = limits

    def sign_in(self, person: MicrosoftPerson, ip: str, device: str | None) -> Opened | CodeNeeded:
        actor = Actor("system", ip_address=ip or None)
        with self._db.region_wide("account.microsoft_sign_in", actor, writable=True) as tx:
            tenant = _tenant(tx, person.tenant_id)
            if tenant is None:
                tx.audit("account.microsoft_sign_in", "user", None, succeeded=False, reason="Tenant not approved")
                failed = TENANT_NOT_APPROVED
            else:
                failed = None
        if failed is not None:
            raise failed  # after the audit entry is saved
        assert tenant is not None
        organization_id = UUID(str(tenant["organization_id"]))
        with self._db.region_wide("account.microsoft_sign_in", actor, writable=True) as tx:
            _lock_identity(tx, person)
            found = tx.row(
                "select i.user_id, u.status from identity.microsoft_identities i join identity.users u"
                " on u.id = i.user_id where i.tenant_id = %s and i.object_id = %s for update of u",
                [person.tenant_id, person.object_id],
            )
            if found is None:
                # Without sign-up at the first sign-in, only someone invited by the organization comes in.
                invited = None if person.email is None else _vouched_invitation(tx, organization_id, person.email)
                if not tenant["create_users_on_first_sign_in"] and invited is None:
                    raise NO_ACCOUNT
                if person.email is None:
                    raise NO_EMAIL
                user_id = self._create(tx, organization_id, person)
                if invited is not None:
                    join(tx, invited, user_id)
            else:
                user_id = found["user_id"]
                if found["status"] != "active":
                    raise SUSPENDED
            member = tx.row(
                "select status from tenancy.organization_members where organization_id = %s and user_id = %s",
                [organization_id, user_id],
            )
            roles: dict[str, list[str]] = {"added": [], "removed": []}
            if member is not None and member["status"] == "active":
                roles = sync_roles(tx, organization_id, user_id, person)
            who = Actor("user", user_id, ip or None)
            if not person.second_step and has_second_step(tx, user_id):
                tx.audit(
                    "account.microsoft_sign_in",
                    "user",
                    user_id,
                    after={"second_step": "needed", "roles": roles},
                    actor=who,
                    organization_id=organization_id,
                )
                return CodeNeeded(user_id)
            tx.execute("update identity.users set last_seen_at = now() where id = %s", [user_id])
            opened = open_session(tx, self._limits, user_id, "microsoft", device, ip, second_step=person.second_step)
            after = {"session_id": opened.session_id, "second_step": "microsoft" if person.second_step else "none"}
            tx.audit(
                "account.microsoft_sign_in",
                "user",
                user_id,
                after={**after, "roles": roles},
                actor=who,
                organization_id=organization_id,  # in the organization's own log, with the roles it changed
            )
            return opened

    def _create(self, tx: Transaction, organization_id: UUID, person: MicrosoftPerson) -> UUID:
        name = person.name or (person.email or "").split("@")[0] or "Microsoft user"
        user = tx.row(
            "insert into identity.users (display_name, contact_email, status) values (%s, %s, 'active') returning id",
            [name, person.email],
        )
        assert user is not None
        tx.execute(
            "insert into identity.microsoft_identities (tenant_id, object_id, user_id) values (%s, %s, %s)",
            [person.tenant_id, person.object_id, user["id"]],
        )
        tx.execute(
            "insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)",
            [organization_id, user["id"]],
        )
        tx.audit(
            "account.microsoft_first_sign_in",
            "user",
            user["id"],
            after={"organization_id": organization_id, "tenant_id": person.tenant_id},
            organization_id=organization_id,
        )
        return UUID(str(user["id"]))

    def link(self, user_id: UUID, session_id: UUID, person: MicrosoftPerson, ip: str) -> bool:
        """Links Microsoft to the signed-in person's account. False when it was linked to them already."""
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.link_microsoft", actor, writable=True) as tx:
            if _tenant(tx, person.tenant_id) is None:
                tx.audit("me.link_microsoft", "user", user_id, succeeded=False, reason="Tenant not approved")
                refused = TENANT_NOT_APPROVED
            else:
                refused = None
        if refused is not None:
            raise refused
        with self._db.region_wide("me.link_microsoft", actor, writable=True) as tx:
            _lock_identity(tx, person)
            found = tx.row(
                "select user_id from identity.microsoft_identities where tenant_id = %s and object_id = %s",
                [person.tenant_id, person.object_id],
            )
            if found is not None:
                if found["user_id"] != user_id:
                    raise ALREADY_LINKED
                return False
            tx.execute(
                "insert into identity.microsoft_identities (tenant_id, object_id, user_id) values (%s, %s, %s)",
                [person.tenant_id, person.object_id, user_id],
            )
            tx.audit("me.link_microsoft", "user", user_id, after={"tenant_id": person.tenant_id})
            return True
