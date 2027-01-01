"""Accounts with email and password: the work inside the database, with the sign-in login.

The answers to the outside world never show whether an address has an account. That is the job of auth_api.py;
here, each operation returns what happened so it can decide what to send, and which mail.

Links work once. Only a SHA-256 fingerprint is stored, and a new link switches off older ones of the same kind.
Links to confirm an address are the exception: each one carries the password of its own sign-up, and confirming
the address with one of them switches off the others. So whoever signs up first with someone else's address
cannot choose the password that the owner of the address later confirms.
"""

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, LiteralString
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.invitations import INVITATION_LASTS, OPEN_INVITATION, join
from llm_control.passwords import (
    MIN_LENGTH,
    hash_password,
    needs_new_hash,
    normalized,
    password_problem,
    personal_words,
    stand_in_hash,
    verify_password,
)
from llm_control.second_steps import SecondSteps, has_second_step
from llm_control.sessions import Opened, SessionLimits, end_sessions, open_session
from llm_control.tokens import LINK_REFUSED, fingerprint
from llm_shared.errors import ApiError

VERIFY_EMAIL_LINK = timedelta(hours=24)
RESET_PASSWORD_LINK = timedelta(minutes=30)
CHOOSE_PASSWORD_LINK = INVITATION_LASTS  # a new emergency account: as long as an invitation

type Purpose = Literal["verify_email", "reset_password", "choose_password"]


@dataclass(frozen=True)
class Outgoing:
    """A mail to send once the answer has gone out."""

    kind: Literal[
        "verify_email",
        "already_registered",
        "reset_password",
        "choose_password",
        "emergency_sign_in",
        "invitation",
        "model_retired",
    ]
    to: str
    token: str | None = None  # None for already_registered, which links to the reset page without one
    language: str | None = None
    details: dict[str, str] = field(default_factory=dict)  # more words for the mail, such as the device


@dataclass(frozen=True)
class WrongTry:
    """The email or the password is wrong, or there is no account. record_wrong_try records it."""

    user_id: UUID | None = None


@dataclass(frozen=True)
class SecondStepNeeded:
    """The password was right, and the person has a second step: no session until a code is entered."""

    user_id: UUID
    password_set_at: datetime  # a new password before the code ends the waiting sign-in


def is_short(password: str) -> bool:
    """Shorter than 15 characters, which is allowed only with a second step."""
    return len(normalized(password)) < MIN_LENGTH


def _switch_off_links(tx: Transaction, user_id: UUID, purpose: Purpose) -> None:
    tx.execute(
        "update identity.one_time_tokens set used_at = now() where user_id = %s and purpose = %s and used_at is null",
        [user_id, purpose],
    )


def new_link(
    tx: Transaction,
    user_id: UUID,
    purpose: Purpose,
    lasts: timedelta,
    password_hash: str | None = None,
    invitation_id: UUID | None = None,
) -> str:
    """A new link. One to confirm an address carries the password of its sign-up, and the invitation it came
    from, and leaves the others usable."""
    token = secrets.token_urlsafe(32)
    if purpose != "verify_email":
        _switch_off_links(tx, user_id, purpose)
    tx.execute(
        "insert into identity.one_time_tokens (token_hash, user_id, purpose, expires_at, password_hash, invitation_id)"
        " values (%s, %s, %s, now() + %s, %s, %s)",
        [fingerprint(token), user_id, purpose, lasts, password_hash, invitation_id],
    )
    return token


def _invitation_for(tx: Transaction, token: str | None, email: str) -> UUID | None:
    """The open invitation behind a sign-up's invitation token, if it is for this very address. Nothing is said
    about one that is not: the sign-up answers the same either way."""
    if token is None:
        return None
    found = tx.row(OPEN_INVITATION + " and i.email = %s", [fingerprint(token), email])
    return found["id"] if found else None


SECOND_STEP_EXPIRED = ApiError(
    401, "second_step_expired", "This sign-in took too long. Sign in with your password again."
)

USE_MICROSOFT = ApiError(
    403, "use_microsoft", "Your company signs in with Microsoft here. Use the Microsoft button.", param="email"
)

# An address at a domain that its organization proved and keeps for Microsoft sign-in. %s is the address.
MICROSOFT_ONLY: LiteralString = (
    "exists (select from tenancy.organization_domains d where d.domain = split_part(%s, '@', 2)"
    " and d.verified_at is not null and d.require_microsoft)"
)


def microsoft_only(tx: Transaction, email: str) -> bool:
    found = tx.row(f"select {MICROSOFT_ONLY} as only", [email])
    return bool(found and found["only"])


@dataclass(frozen=True)
class _Link:
    user_id: UUID
    password_hash: str | None  # only links to confirm an address carry one
    invitation_id: UUID | None  # and perhaps the invitation the sign-up came from


def _use_link(tx: Transaction, token: str, *purposes: Purpose) -> _Link:
    """Marks the link used and returns what it carries, or refuses it the same way for every reason."""
    found = tx.row(
        "select user_id, password_hash, invitation_id from identity.one_time_tokens"
        " where token_hash = %s and purpose = any(%s)"
        " and used_at is null and expires_at > now() for update",
        [fingerprint(token), list(purposes)],
    )
    if found is None:
        raise LINK_REFUSED
    tx.execute("update identity.one_time_tokens set used_at = now() where token_hash = %s", [fingerprint(token)])
    return _Link(found["user_id"], found["password_hash"], found["invitation_id"])


def _weak(problem: str, field: str = "password") -> ApiError:
    return ApiError(422, "password_not_accepted", problem, param=field, fields={field: problem})


def _lock_address(tx: Transaction, email: str) -> None:
    """Two sign-ups for one address at once wait for each other, so there is never a second account."""
    tx.execute("select pg_advisory_xact_lock(hashtextextended('login_email:' || lower(%s), 0))", [email])


class Accounts:
    def __init__(
        self, db: Database, limits: SessionLimits, second_steps: SecondSteps, extra_leaked_list: Path | None = None
    ) -> None:
        self._db = db
        self._limits = limits
        self._second_steps = second_steps
        self._extra = extra_leaked_list

    def password_problem(
        self, password: str, email: str, display_name: str, *, has_second_step: bool = False
    ) -> str | None:
        """Why the password is refused, or None. 8 characters are enough with a second step, 15 without."""
        personal = personal_words(email, display_name)
        return password_problem(password, has_second_step=has_second_step, personal=personal, extra_list=self._extra)

    def sign_up(
        self, email: str, password: str, display_name: str, ip: str, invitation_token: str | None = None
    ) -> Outgoing:
        if problem := self.password_problem(password, email, display_name):
            raise _weak(problem)
        new_hash = hash_password(password)  # made in every case, so a known address takes as long
        with self._db.region_wide("account.sign_up", Actor("system", ip_address=ip), writable=True) as tx:
            if microsoft_only(tx, email):  # says only what the domain's organization chose, nothing of accounts
                raise USE_MICROSOFT
            _lock_address(tx, email)
            known = tx.row(
                "select p.user_id, p.verified_at, u.language from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.login_email = %s",
                [email],
            )
            if known is not None and known["verified_at"] is not None:
                return Outgoing("already_registered", email, language=known["language"])
            if known is not None:
                # Not confirmed yet: a link of its own, which confirms this sign-up's password and no other.
                invitation = _invitation_for(tx, invitation_token, email)
                token = new_link(tx, known["user_id"], "verify_email", VERIFY_EMAIL_LINK, new_hash, invitation)
                tx.audit("account.verify_link_sent", "user", known["user_id"], reason="Signed up again")
                return Outgoing("verify_email", email, token, known["language"])
            user = tx.row(
                "insert into identity.users (display_name, contact_email) values (%s, %s) returning id",
                [display_name, email],
            )
            assert user is not None
            tx.execute(
                "insert into identity.password_logins (user_id, login_email, password_hash) values (%s, %s, %s)",
                [user["id"], email, new_hash],
            )
            invitation = _invitation_for(tx, invitation_token, email)
            token = new_link(tx, user["id"], "verify_email", VERIFY_EMAIL_LINK, new_hash, invitation)
            tx.audit("account.sign_up", "user", user["id"], after={"status": "pending"})
            return Outgoing("verify_email", email, token)

    def verify_email(self, token: str, ip: str) -> None:
        with self._db.region_wide("account.verify_email", Actor("system", ip_address=ip), writable=True) as tx:
            link = _use_link(tx, token, "verify_email")
            user_id = link.user_id
            # The password of the sign-up that sent this link, and only while the address is not confirmed yet.
            tx.execute(
                "update identity.password_logins set password_hash = coalesce(%s, password_hash), changed_at = now()"
                " where user_id = %s and verified_at is null",
                [link.password_hash, user_id],
            )
            tx.execute(
                "update identity.password_logins set verified_at = coalesce(verified_at, now()) where user_id = %s",
                [user_id],
            )
            _switch_off_links(tx, user_id, "verify_email")
            tx.execute("update identity.users set status = 'active' where id = %s and status = 'pending'", [user_id])
            tx.audit("account.verify_email", "user", user_id, after={"status": "active"})
            if link.invitation_id is not None:
                # Still open, and the confirmed address is the invited one: the sign-up joins.
                invitation = tx.row(
                    "select i.* from tenancy.invitations i join tenancy.organizations g on g.id = i.organization_id"
                    " join identity.password_logins p on p.user_id = %s and p.login_email = i.email"
                    " where i.id = %s and i.accepted_at is null and i.cancelled_at is null and i.expires_at > now()"
                    " and g.status = 'active' for update of i",
                    [user_id, link.invitation_id],
                )
                if invitation is not None:
                    join(tx, invitation, user_id, Actor("user", user_id, ip or None))

    def sign_in(self, email: str, password: str, ip: str, device: str | None) -> Opened | SecondStepNeeded | WrongTry:
        """A wrong try for a real account, an unknown and an erased address all do the same work here.

        The slow password check holds no lock and writes nothing, so tries for a real account run side by side like
        any others. record_wrong_try then writes one audit entry for every wrong try, with or without an account.
        """
        actor = Actor("system", ip_address=ip)
        with self._db.region_wide("account.sign_in", actor, writable=False) as tx:
            found = tx.row(
                "select p.user_id, p.password_hash, u.status from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.login_email = %s",
                [email],
            )
        right = verify_password(password, found["password_hash"] if found else stand_in_hash())
        if found is None or found["status"] == "erased":
            return WrongTry()
        user_id: UUID = found["user_id"]
        if not right:
            return WrongTry(user_id)
        with self._db.region_wide("account.sign_in", actor, writable=True) as tx:
            now = tx.row(
                "select p.password_hash, p.verified_at, p.changed_at, u.status from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.user_id = %s for update of p",
                [user_id],
            )
            assert now is not None
            if now["password_hash"] != found["password_hash"] or now["status"] == "erased":
                # Right for a password that was changed, or an account erased, in the meantime.
                tx.audit("account.sign_in", "user", user_id, succeeded=False, reason="Changed during sign-in")
                return WrongTry(user_id)
            # Only someone who knows the password learns this. Raising undoes the transaction.
            if now["verified_at"] is None:
                raise ApiError(403, "email_not_confirmed", "Confirm your email address first. Look for our mail.")
            if now["status"] == "suspended":
                raise ApiError(403, "account_suspended", "This account is suspended. Ask your administrator.")
            # Platform owners keep their password, so a region can always be reached when Microsoft cannot.
            owner = tx.row("select 1 from identity.platform_owners where user_id = %s", [user_id])
            if owner is None and microsoft_only(tx, email):
                raise USE_MICROSOFT
            new_hash = hash_password(password) if needs_new_hash(now["password_hash"]) else now["password_hash"]
            tx.execute(
                "update identity.password_logins set failed_count = 0, locked_until = null, password_hash = %s,"
                " short_password = %s where user_id = %s",
                [new_hash, is_short(password), user_id],
            )
            if has_second_step(tx, user_id):
                tx.audit("account.sign_in", "user", user_id, after={"second_step": "needed"})
                return SecondStepNeeded(user_id, now["changed_at"])
            tx.execute("update identity.users set last_seen_at = now() where id = %s", [user_id])
            opened = open_session(tx, self._limits, user_id, "password", device, ip)
            tx.audit("account.sign_in", "user", user_id, after={"session_id": opened.session_id})
            return opened

    def finish_sign_in(
        self,
        user_id: UUID,
        password_set_at: datetime | None,
        given: str,
        ip: str,
        device: str | None,
        method: Literal["password", "microsoft"] = "password",
    ) -> Opened | None:
        """The second step of a sign-in. None means the code was wrong.

        Raises SECOND_STEP_EXPIRED when the password changed since a password sign-in's first step: a reset shuts
        the door. A Microsoft sign-in used no password, so a change of it does not matter there.
        """
        actor = Actor("user", user_id, ip or None)
        with self._db.region_wide("account.second_step", actor, writable=True) as tx:
            person = tx.row(
                "select u.status, p.changed_at from identity.users u left join identity.password_logins p"
                " on p.user_id = u.id where u.id = %s for update of u",
                [user_id],
            )
            if person is None or (method == "password" and person["changed_at"] != password_set_at):
                raise SECOND_STEP_EXPIRED
            if person["status"] != "active":
                raise ApiError(403, "account_suspended", "This account is suspended. Ask your administrator.")
            kind = self._second_steps.check_code(tx, user_id, given)
            if kind is None:
                tx.audit("account.second_step", "user", user_id, succeeded=False, reason="Wrong code")
                return None
            tx.execute("update identity.users set last_seen_at = now() where id = %s", [user_id])
            opened = open_session(tx, self._limits, user_id, method, device, ip, second_step=True)
            tx.audit("account.second_step", "user", user_id, after={"session_id": opened.session_id, "with": kind})
            return opened

    def emergency_alerts(self, user_id: UUID, device: str | None, ip: str) -> list[Outgoing]:
        """When an emergency account signs in: an alert for every platform owner, that account included."""
        with self._db.region_wide("account.sign_in", Actor("user", user_id, ip or None)) as tx:
            owners = tx.rows(
                "select u.contact_email, u.language from identity.platform_owners o"
                " join identity.users u on u.id = o.user_id where u.status = 'active'"
                " and exists (select from identity.platform_owners e where e.user_id = %s and e.is_emergency_account)"
                " order by u.id",
                [user_id],
            )
            who = tx.row("select display_name from identity.users where id = %s", [user_id])
        if not owners or who is None:
            return []
        details = {"name": who["display_name"], "device": device or "an unknown device", "address": ip or "unknown"}
        return [
            Outgoing("emergency_sign_in", str(o["contact_email"]), language=o["language"], details=details)
            for o in owners
        ]

    def record_wrong_try(self, wrong: WrongTry, ip: str) -> None:
        """The same audit entry, and so the same wait for the audit chain, whether or not the account exists.

        For an address without an account the entry names no one: the address itself may be personal.
        """
        # The account's row is not touched: tries are counted in Valkey, so this waits for nothing that only a real
        # account has. password_logins.failed_count therefore stays 0.
        with self._db.region_wide("account.sign_in", Actor("system", ip_address=ip), writable=True) as tx:
            tx.audit("account.sign_in", "user", wrong.user_id, succeeded=False, reason="Wrong email or password")

    def record_wrong_current_password(self, user_id: UUID, session_id: UUID, ip: str) -> None:
        """A wrong current password names the person and the session that tried it, unlike a wrong sign-in."""
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.change_password", actor, writable=True) as tx:
            tx.audit("me.change_password", "user", user_id, succeeded=False, reason="Wrong current password")

    def sign_out(self, session_id: UUID, user_id: UUID, ip: str) -> None:
        actor = Actor("user", user_id, ip, session_id)
        with self._db.region_wide("account.sign_out", actor, writable=True) as tx:
            ended = tx.execute(
                "update identity.sessions set ended_at = now(), end_reason = 'sign_out'"
                " where id = %s and user_id = %s and ended_at is null",
                [session_id, user_id],
            )
            if ended:
                tx.audit("account.sign_out", "session", session_id)

    def forgot_password(self, email: str, ip: str) -> Outgoing | None:
        """None means there is no account, which only auth_api.py may know."""
        with self._db.region_wide("account.forgot_password", Actor("system", ip_address=ip), writable=True) as tx:
            found = tx.row(
                "select p.user_id, u.language from identity.password_logins p join identity.users u on u.id = p.user_id"
                " where p.login_email = %s and u.status <> 'erased'",
                [email],
            )
            if found is None:
                return None
            token = new_link(tx, found["user_id"], "reset_password", RESET_PASSWORD_LINK)
            tx.audit("account.reset_link_sent", "user", found["user_id"])
            return Outgoing("reset_password", email, token, found["language"])

    def reset_password(self, token: str, password: str, ip: str) -> str:
        """Sets the new password, ends every session of the person and returns their address."""
        with self._db.region_wide("account.reset_password", Actor("system", ip_address=ip), writable=True) as tx:
            user_id = _use_link(tx, token, "reset_password", "choose_password").user_id
            tx.execute("select 1 from identity.users where id = %s for update", [user_id])  # as removing an app does
            person = tx.row(
                "select p.login_email, u.display_name from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.user_id = %s",
                [user_id],
            )
            assert person is not None
            email = str(person["login_email"])
            second = has_second_step(tx, user_id)
            if problem := self.password_problem(password, email, person["display_name"], has_second_step=second):
                raise _weak(problem)  # the link stays usable: this transaction is undone
            tx.execute(
                "update identity.password_logins set password_hash = %s, changed_at = now(), failed_count = 0,"
                " locked_until = null, verified_at = coalesce(verified_at, now()), short_password = %s"
                " where user_id = %s",
                [hash_password(password), is_short(password), user_id],
            )
            # Opening the mail proves the address. Links of earlier sign-ups must not bring back their password.
            _switch_off_links(tx, user_id, "verify_email")
            tx.execute("update identity.users set status = 'active' where id = %s and status = 'pending'", [user_id])
            ended = end_sessions(tx, user_id, "password_change")
            tx.audit("account.reset_password", "user", user_id, after={"sessions_ended": ended})
            return email

    def change_password(self, user_id: UUID, session_id: UUID, current: str, new: str, ip: str) -> WrongTry | None:
        """Changes the password of a signed-in person and ends every other session; this one stays.

        A wrong current password returns WrongTry, so the caller counts it like a wrong sign-in. The slow check
        holds no lock, as in sign_in.
        """
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.change_password", actor) as tx:
            found = tx.row(
                "select p.password_hash, p.login_email, u.display_name from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.user_id = %s",
                [user_id],
            )
            second = has_second_step(tx, user_id)
        if found is None:
            raise ApiError(409, "no_password", "This account signs in with Microsoft, so it has no password here.")
        if not verify_password(current, found["password_hash"]):
            return WrongTry(user_id)
        problem = self.password_problem(new, str(found["login_email"]), found["display_name"], has_second_step=second)
        if problem:
            raise _weak(problem, "new_password")
        new_hash = hash_password(new)
        with self._db.region_wide("me.change_password", actor, writable=True) as tx:
            # Waits for an app being removed at the same moment, then checks again that a short password may stay.
            tx.execute("select 1 from identity.users where id = %s for update", [user_id])
            if is_short(new) and not has_second_step(tx, user_id):
                problem = self.password_problem(new, str(found["login_email"]), found["display_name"])
                raise _weak(problem or "Use at least 15 characters.", "new_password")
            changed = tx.execute(
                "update identity.password_logins set password_hash = %s, changed_at = now(), short_password = %s"
                " where user_id = %s and password_hash = %s",
                [new_hash, is_short(new), user_id, found["password_hash"]],
            )
            if not changed:  # changed by a reset in the meantime
                raise ApiError(409, "changed_by_someone_else", "The password was just changed. Sign in again.")
            ended = end_sessions(tx, user_id, "password_change", keep=session_id)
            tx.audit("me.change_password", "user", user_id, after={"other_sessions_ended": ended})
        return None
