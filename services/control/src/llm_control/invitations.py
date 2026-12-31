"""Invitations: how a person joins an organization.

- An invitation is for one email address, with one role, and perhaps a project and a team. It works for 7 days.
  Its link holds a secret token; only the token's fingerprint is stored. A new invitation for the same address
  replaces the open one.
- It is accepted only by its own address: a confirmed email account with that address, or a Microsoft account
  that the inviting organization vouches for, from a tenant it approved and at a domain it proved. Microsoft
  does not confirm every address it sends, so that alone is not enough.
- Someone who signs up from an invitation joins once the address is confirmed: the confirming link carries it.

Accepting runs with the sign-in login, because the person is not a member yet.
"""

import secrets
from datetime import timedelta
from typing import Any, LiteralString
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.tokens import LINK_REFUSED, fingerprint
from llm_shared.errors import ApiError

INVITATION_LASTS = timedelta(days=7)

FOR_ANOTHER_ADDRESS = ApiError(
    403,
    "invitation_for_another_address",
    "This invitation is for another email address. Sign in with that address, or ask for a new invitation.",
)
SUSPENDED_HERE = ApiError(
    409, "member_suspended", "Your access to this organization is suspended. Ask its administrator."
)

# The invitation behind a token, while it can still be accepted. %s is the token's fingerprint.
OPEN_INVITATION: LiteralString = (
    "select i.* from tenancy.invitations i join tenancy.organizations g on g.id = i.organization_id"
    " where i.token_hash = %s and i.accepted_at is null and i.cancelled_at is null and i.expires_at > now()"
    " and g.status = 'active'"
)


def record(row: dict[str, Any]) -> dict[str, Any]:
    """An invitation as the API shows it: never its token."""
    return {
        "organization_id": row["organization_id"],
        "id": row["id"],
        "email": str(row["email"]),
        "role_code": row["role_code"],
        "project_id": row["project_id"],
        "team_id": row["team_id"],
        "invited_by": row["invited_by"],
        "expires_at": row["expires_at"],
        "accepted_by": row["accepted_by"],
        "accepted_at": row["accepted_at"],
        "cancelled_at": row["cancelled_at"],
    }


def invite(
    tx: Transaction,
    organization_id: UUID,
    email: str,
    role_code: str,
    invited_by: UUID,
    project_id: UUID | None = None,
    team_id: UUID | None = None,
    *,
    replace: bool = True,
) -> tuple[dict[str, Any], str]:
    """A new invitation, and the token for its link. replace withdraws an open one for the same address."""
    token = secrets.token_urlsafe(32)
    if replace:
        for old in tx.rows(
            "update tenancy.invitations set cancelled_at = now() where organization_id = %s and email = %s"
            " and accepted_at is null and cancelled_at is null returning id, cancelled_at",
            [organization_id, email],
        ):
            tx.audit(
                "invitation.remove",
                "invitation",
                old["id"],
                after={"cancelled_at": old["cancelled_at"]},
                reason="Replaced by a new invitation",
            )
    row = tx.row(
        "insert into tenancy.invitations"
        " (organization_id, email, role_code, project_id, team_id, token_hash, invited_by, expires_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, now() + %s) returning *",
        [organization_id, email, role_code, project_id, team_id, fingerprint(token), invited_by, INVITATION_LASTS],
    )
    assert row is not None
    return row, token


def address_is_theirs(tx: Transaction, user_id: UUID, invitation: dict[str, Any]) -> bool:
    found = tx.row(
        "select exists (select from identity.password_logins p where p.user_id = %(user)s"
        "   and p.login_email = %(email)s and p.verified_at is not null)"
        " or exists (select from identity.microsoft_identities m"
        "   join identity.users u on u.id = m.user_id"
        "   join tenancy.microsoft_tenants t on t.tenant_id = m.tenant_id and t.organization_id = %(org)s"
        "     and t.approved_at is not null"
        "   join tenancy.organization_domains d on d.organization_id = %(org)s and d.verified_at is not null"
        "     and d.domain = split_part(%(email)s, '@', 2)"
        "   where m.user_id = %(user)s and u.contact_email = %(email)s) as theirs",
        {"user": user_id, "email": str(invitation["email"]), "org": invitation["organization_id"]},
    )
    return bool(found and found["theirs"])


def join(tx: Transaction, invitation: dict[str, Any], user_id: UUID, by: Actor | None = None) -> None:
    """Makes the person a member with the invitation's role, and marks it accepted. Saved with its audit entry,
    which names `by` when the transaction's own actor is not the person, such as at the first sign-in."""
    org = invitation["organization_id"]
    member = tx.row(
        "select status from tenancy.organization_members where organization_id = %s and user_id = %s for update",
        [org, user_id],
    )
    if member is None:
        tx.execute(
            "insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)", [org, user_id]
        )
    elif member["status"] == "suspended":
        raise SUSPENDED_HERE
    elif member["status"] != "active":  # removed earlier, or waiting for approval: the invitation decides
        tx.execute(
            "update tenancy.organization_members set status = 'active', joined_at = now()"
            " where organization_id = %s and user_id = %s",
            [org, user_id],
        )
    # A role that ran out gives nothing, so it must not stand in the way of the same role from the invitation.
    tx.execute(
        "delete from tenancy.role_assignments where organization_id = %s and user_id = %s and role_code = %s"
        " and project_id is not distinct from %s and expires_at <= now()",
        [org, user_id, invitation["role_code"], invitation["project_id"]],
    )
    tx.execute(
        "insert into tenancy.role_assignments (organization_id, user_id, role_code, project_id, granted_by)"
        " values (%s, %s, %s, %s, %s) on conflict do nothing",
        [org, user_id, invitation["role_code"], invitation["project_id"], invitation["invited_by"]],
    )
    if invitation["team_id"] is not None:
        tx.execute(
            "insert into tenancy.team_members (organization_id, team_id, user_id) values (%s, %s, %s)"
            " on conflict do nothing",
            [org, invitation["team_id"], user_id],
        )
    tx.execute(
        "update tenancy.invitations set accepted_by = %s, accepted_at = now() where id = %s",
        [user_id, invitation["id"]],
    )
    tx.audit(
        "invitation.accept",
        "invitation",
        invitation["id"],
        after={"user_id": user_id, "role_code": invitation["role_code"], "project_id": invitation["project_id"]},
        organization_id=org,
        actor=by,
    )


class Invitations:
    def __init__(self, db: Database) -> None:
        self._db = db  # the sign-in login

    def accept(self, user_id: UUID, session_id: UUID, token: str, ip: str) -> UUID:
        """Returns the organization joined."""
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.accept_invitation", actor, writable=True) as tx:
            invitation = tx.row(OPEN_INVITATION + " for update of i", [fingerprint(token)])
            if invitation is None:
                raise LINK_REFUSED
            if not address_is_theirs(tx, user_id, invitation):
                raise FOR_ANOTHER_ADDRESS
            join(tx, invitation, user_id)
            organization_id: UUID = invitation["organization_id"]
            return organization_id
