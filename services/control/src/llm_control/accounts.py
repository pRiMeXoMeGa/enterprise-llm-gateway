"""Accounts with email and password: the work inside the database, with the sign-in login.

The answers to the outside world never show whether an address has an account. That is the job of auth_api.py;
here, each operation returns what happened so it can decide what to send, and which mail.

Links work once. Only a SHA-256 fingerprint is stored, and a new link switches off older ones of the same kind.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.passwords import (
    hash_password,
    needs_new_hash,
    password_problem,
    personal_words,
    stand_in_hash,
    verify_password,
)
from llm_shared.errors import ApiError

VERIFY_EMAIL_LINK = timedelta(hours=24)
RESET_PASSWORD_LINK = timedelta(minutes=30)
SESSION_AT_MOST = timedelta(days=30)  # step 1.06 makes this a setting, with the 12 hours without use

type Purpose = Literal["verify_email", "reset_password"]


@dataclass(frozen=True)
class Outgoing:
    """A mail to send once the answer has gone out."""

    kind: Literal["verify_email", "already_registered", "reset_password"]
    to: str
    token: str | None = None  # None for already_registered, which links to the reset page without one
    language: str | None = None


@dataclass(frozen=True)
class SignedIn:
    session_id: UUID
    user_id: UUID


def fingerprint(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _new_link(tx: Transaction, user_id: UUID, purpose: Purpose, lasts: timedelta) -> str:
    token = secrets.token_urlsafe(32)
    tx.execute(
        "update identity.one_time_tokens set used_at = now() where user_id = %s and purpose = %s and used_at is null",
        [user_id, purpose],
    )
    tx.execute(
        "insert into identity.one_time_tokens (token_hash, user_id, purpose, expires_at)"
        " values (%s, %s, %s, now() + %s)",
        [fingerprint(token), user_id, purpose, lasts],
    )
    return token


LINK_REFUSED = ApiError(
    400, "link_not_valid", "This link has expired or was already used. Ask for a new one.", param="token"
)


def _use_link(tx: Transaction, token: str, purpose: Purpose) -> UUID:
    """Marks the link used and returns its person, or refuses it the same way for every reason."""
    found = tx.row(
        "select user_id from identity.one_time_tokens where token_hash = %s and purpose = %s"
        " and used_at is null and expires_at > now() for update",
        [fingerprint(token), purpose],
    )
    if found is None:
        raise LINK_REFUSED
    tx.execute("update identity.one_time_tokens set used_at = now() where token_hash = %s", [fingerprint(token)])
    user_id: UUID = found["user_id"]
    return user_id


def _weak(problem: str) -> ApiError:
    return ApiError(422, "password_not_accepted", problem, param="password", fields={"password": problem})


def _lock_address(tx: Transaction, email: str) -> None:
    """Two sign-ups for one address at once wait for each other, so there is never a second account."""
    tx.execute("select pg_advisory_xact_lock(hashtextextended('login_email:' || lower(%s), 0))", [email])


class Accounts:
    def __init__(self, db: Database, extra_leaked_list: Path | None = None) -> None:
        self._db = db
        self._extra = extra_leaked_list

    def password_problem(self, password: str, email: str, display_name: str) -> str | None:
        # Nobody has a second step at sign-up or reset yet; step 1.07 adds it.
        personal = personal_words(email, display_name)
        return password_problem(password, has_second_step=False, personal=personal, extra_list=self._extra)

    def sign_up(self, email: str, password: str, display_name: str, ip: str) -> Outgoing:
        if problem := self.password_problem(password, email, display_name):
            raise _weak(problem)
        new_hash = hash_password(password)  # made in every case, so a known address takes as long
        with self._db.region_wide("account.sign_up", Actor("system", ip_address=ip), writable=True) as tx:
            _lock_address(tx, email)
            known = tx.row(
                "select p.user_id, p.verified_at, u.language from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.login_email = %s",
                [email],
            )
            if known is not None and known["verified_at"] is not None:
                return Outgoing("already_registered", email, language=known["language"])
            if known is not None:
                # Not confirmed yet: a new link, but the password stays, so nobody can take over the address.
                token = _new_link(tx, known["user_id"], "verify_email", VERIFY_EMAIL_LINK)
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
            token = _new_link(tx, user["id"], "verify_email", VERIFY_EMAIL_LINK)
            tx.audit("account.sign_up", "user", user["id"], after={"status": "pending"})
            return Outgoing("verify_email", email, token)

    def verify_email(self, token: str, ip: str) -> None:
        with self._db.region_wide("account.verify_email", Actor("system", ip_address=ip), writable=True) as tx:
            user_id = _use_link(tx, token, "verify_email")
            tx.execute(
                "update identity.password_logins set verified_at = coalesce(verified_at, now()) where user_id = %s",
                [user_id],
            )
            tx.execute("update identity.users set status = 'active' where id = %s and status = 'pending'", [user_id])
            tx.audit("account.verify_email", "user", user_id, after={"status": "active"})

    def sign_in(self, email: str, password: str, ip: str, device: str | None) -> SignedIn | None:
        """None means the email or password is wrong, and for an unknown address too."""
        with self._db.region_wide("account.sign_in", Actor("system", ip_address=ip), writable=True) as tx:
            found = tx.row(
                "select p.user_id, p.password_hash, p.verified_at, u.status from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.login_email = %s for update of p",
                [email],
            )
            right = verify_password(password, found["password_hash"] if found else stand_in_hash())
            if found is None or found["status"] == "erased":
                return None
            user_id: UUID = found["user_id"]
            if not right:
                tx.execute(
                    "update identity.password_logins set failed_count = failed_count + 1 where user_id = %s",
                    [user_id],
                )
                tx.audit("account.sign_in", "user", user_id, succeeded=False, reason="Wrong password")
                return None
            # Only someone who knows the password learns this.
            if found["verified_at"] is None:
                raise ApiError(403, "email_not_confirmed", "Confirm your email address first. Look for our mail.")
            if found["status"] == "suspended":
                raise ApiError(403, "account_suspended", "This account is suspended. Ask your administrator.")
            new_hash = hash_password(password) if needs_new_hash(found["password_hash"]) else found["password_hash"]
            tx.execute(
                "update identity.password_logins set failed_count = 0, locked_until = null, password_hash = %s"
                " where user_id = %s",
                [new_hash, user_id],
            )
            tx.execute("update identity.users set last_seen_at = now() where id = %s", [user_id])
            session = tx.row(
                "insert into identity.sessions (user_id, sign_in_method, device_name, ip_address, expires_at)"
                " values (%s, 'password', %s, %s, now() + %s) returning id",
                [user_id, device, ip, SESSION_AT_MOST],
            )
            assert session is not None
            tx.audit("account.sign_in", "user", user_id, after={"session_id": session["id"]})
            return SignedIn(session["id"], user_id)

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
            token = _new_link(tx, found["user_id"], "reset_password", RESET_PASSWORD_LINK)
            tx.audit("account.reset_link_sent", "user", found["user_id"])
            return Outgoing("reset_password", email, token, found["language"])

    def reset_password(self, token: str, password: str, ip: str) -> str:
        """Sets the new password, ends every session of the person and returns their address."""
        with self._db.region_wide("account.reset_password", Actor("system", ip_address=ip), writable=True) as tx:
            user_id = _use_link(tx, token, "reset_password")
            person = tx.row(
                "select p.login_email, u.display_name from identity.password_logins p"
                " join identity.users u on u.id = p.user_id where p.user_id = %s",
                [user_id],
            )
            assert person is not None
            email = str(person["login_email"])
            if problem := self.password_problem(password, email, person["display_name"]):
                raise _weak(problem)  # the link stays usable: this transaction is undone
            tx.execute(
                "update identity.password_logins set password_hash = %s, changed_at = now(), failed_count = 0,"
                " locked_until = null, verified_at = coalesce(verified_at, now()) where user_id = %s",
                [hash_password(password), user_id],
            )
            # Opening the mail proves the address.
            tx.execute("update identity.users set status = 'active' where id = %s and status = 'pending'", [user_id])
            ended = tx.execute(
                "update identity.sessions set ended_at = now(), end_reason = 'password_change'"
                " where user_id = %s and ended_at is null",
                [user_id],
            )
            tx.audit("account.reset_password", "user", user_id, after={"sessions_ended": ended})
            return email
