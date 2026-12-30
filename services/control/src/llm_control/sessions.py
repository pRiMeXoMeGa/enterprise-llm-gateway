"""Sessions: one for each device a person signs in on, renewed with a token that works once.

- Access lasts 10 minutes (the signed access cookie). Then the website renews it with the renewal token.
- Each renewal token works once. Its fingerprint is stored, never the token. A renewal marks it used and gives a
  new one, so the tokens of one session form a family.
- A used token that comes back within 10 seconds, for example from a second tab that renewed at the same
  moment, is refused without harm: that tab already has the new cookies. One that comes back later was copied,
  so the whole session ends.
- A session ends after SESSION_IDLE_HOURS without a renewal, and SESSION_MAX_DAYS after sign-in in any case.
- Every signed-in request checks that its session is still open, so a session ended on another device is
  refused at once.

A session belongs to a person, not an organization, so all of this is named region-wide work for the sign-in login.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from llm_control.database import Actor, Database, Transaction
from llm_control.second_steps import HAS_SECOND_STEP, NEEDS_SECOND_STEP
from llm_shared.errors import ApiError
from llm_shared.pages import Page, decode_cursor, page

REUSE_GRACE = timedelta(seconds=10)
NOT_SIGNED_IN = ApiError(401, "not_signed_in", "Sign in first.")
ALREADY_RENEWED = ApiError(
    409, "already_renewed", "This session was just renewed, for example in another tab. Nothing changed."
)
NO_SUCH_SESSION = ApiError(404, "not_found", "Nothing was found at this address.")

type EndReason = Literal["sign_out", "expired", "admin", "token_reuse", "suspended", "password_change"]


@dataclass(frozen=True)
class SessionLimits:
    idle: timedelta
    at_most: timedelta


@dataclass(frozen=True)
class Opened:
    """A session with a fresh renewal token, for the two cookies."""

    session_id: UUID
    user_id: UUID
    renewal_token: str
    renewal_expires_at: datetime


@dataclass(frozen=True)
class SessionState:
    """What every signed-in request learns about its session, besides that it is open."""

    second_step_at: datetime | None  # when a code was last entered in this session
    has_second_step: bool
    needs_second_step: bool


@dataclass(frozen=True)
class Ended:
    """The renewal ended the session. The website signs the person in again."""

    reason: EndReason


def fingerprint(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def open_session(
    tx: Transaction,
    limits: SessionLimits,
    user_id: UUID,
    method: Literal["password", "microsoft"],
    device: str | None,
    ip: str,
    *,
    second_step: bool = False,
) -> Opened:
    """A new session and its first renewal token, inside the sign-in's own transaction.

    second_step: the person just entered a code, which counts as 'confirm it is you' for the next 10 minutes.
    """
    session = tx.row(
        "insert into identity.sessions (user_id, sign_in_method, device_name, ip_address, expires_at, second_factor_at)"
        " values (%s, %s, %s, %s, now() + %s, case when %s then now() end) returning id",
        [user_id, method, device, ip or None, limits.at_most, second_step],
    )
    assert session is not None
    return _new_token(tx, limits, session["id"], user_id)


def _new_token(tx: Transaction, limits: SessionLimits, session_id: UUID, user_id: UUID) -> Opened:
    token = secrets.token_urlsafe(32)
    row = tx.row(
        "insert into identity.refresh_tokens (token_hash, session_id, expires_at)"
        " select %s, s.id, least(now() + %s, s.expires_at) from identity.sessions s where s.id = %s"
        " returning expires_at",
        [fingerprint(token), limits.idle, session_id],
    )
    assert row is not None
    return Opened(session_id, user_id, token, row["expires_at"])


def end_sessions(tx: Transaction, user_id: UUID, reason: EndReason, *, keep: UUID | None = None) -> int:
    """Ends every open session of a person, except keep. Returns how many ended."""
    return tx.execute(
        "update identity.sessions set ended_at = now(), end_reason = %s"
        " where user_id = %s and ended_at is null and id is distinct from %s",
        [reason, user_id, keep],
    )


class Sessions:
    def __init__(self, db: Database, limits: SessionLimits) -> None:
        self._db = db
        self.limits = limits

    def state(self, session_id: UUID, user_id: UUID) -> SessionState | None:
        """For every signed-in request: None when the session has ended, run out, or sat unused for too long."""
        with self._db.region_wide("session.check", Actor("user", user_id, session_id=session_id)) as tx:
            found = tx.row(
                # A Microsoft sign-in whose token said a second step was used counts as one, for this session.
                f"select s.second_factor_at, ({HAS_SECOND_STEP} or (s.sign_in_method = 'microsoft'"  # noqa: S608
                f" and s.second_factor_at is not null)) as has, {NEEDS_SECOND_STEP} as needs"
                " from identity.sessions s join identity.users u on u.id = s.user_id"
                " where s.id = %(session)s and s.user_id = %(user)s and s.ended_at is null and s.expires_at > now()"
                " and s.last_used_at > now() - %(idle)s and u.status = 'active'",
                {"session": session_id, "user": user_id, "idle": self.limits.idle},
            )
        if found is None:
            return None
        return SessionState(found["second_factor_at"], found["has"], found["needs"])

    def renew(self, token: str, ip: str) -> Opened | Ended:
        """Raises NOT_SIGNED_IN for a token that is unknown or whose session already ended, ALREADY_RENEWED
        for a second use within 10 seconds. Locking the session and token rows makes two renewals wait for each
        other, and the one that waited then reads the token as already used."""
        with self._db.region_wide("session.refresh", Actor("system", ip_address=ip or None), writable=True) as tx:
            found = tx.row(
                "select t.session_id, s.user_id, t.used_at is not null as used, t.used_at > now() - %s as just_used,"
                " s.ended_at is not null as ended, u.status,"
                " s.expires_at <= now() or s.last_used_at <= now() - %s or t.expires_at <= now() as too_old"
                " from identity.refresh_tokens t join identity.sessions s on s.id = t.session_id"
                " join identity.users u on u.id = s.user_id where t.token_hash = %s for update of s, t",
                [REUSE_GRACE, self.limits.idle, fingerprint(token)],
            )
            if found is None or found["ended"]:
                raise NOT_SIGNED_IN  # nothing changes, and raising undoes the lock
            session_id: UUID = found["session_id"]
            user_id: UUID = found["user_id"]
            actor = Actor("user", user_id, ip or None, session_id)
            if found["used"]:
                if found["just_used"]:
                    raise ALREADY_RENEWED
                return self._end(tx, session_id, "token_reuse", actor)
            if found["too_old"]:
                return self._end(tx, session_id, "expired", actor)
            if found["status"] != "active":
                return self._end(tx, session_id, "suspended", actor)
            tx.execute("update identity.refresh_tokens set used_at = now() where token_hash = %s", [fingerprint(token)])
            tx.execute(
                "update identity.sessions set last_used_at = now(), ip_address = coalesce(%s::inet, ip_address)"
                " where id = %s",
                [ip or None, session_id],
            )
            tx.execute("update identity.users set last_seen_at = now() where id = %s", [user_id])
            opened = _new_token(tx, self.limits, session_id, user_id)
            tx.audit("session.refresh", "session", session_id, actor=actor)
            return opened

    def _end(self, tx: Transaction, session_id: UUID, reason: EndReason, actor: Actor) -> Ended:
        tx.execute("update identity.sessions set ended_at = now(), end_reason = %s where id = %s", [reason, session_id])
        tx.audit(f"session.{reason}", "session", session_id, after={"end_reason": reason}, actor=actor)
        return Ended(reason)

    def list_mine(self, user_id: UUID, current: UUID, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        """The person's open sessions, newest first, with the one making the request marked."""
        at, last_id = decode_cursor(cursor, 2) or [None, None]  # sign-in time and ID of the last session shown
        with self._db.region_wide("session.list", Actor("user", user_id, session_id=current)) as tx:
            rows = tx.rows(
                "select id, user_id, sign_in_method, device_name, host(ip_address) as ip_address, created_at,"
                " last_used_at, second_factor_at, expires_at, ended_at, end_reason from identity.sessions"
                " where user_id = %s and ended_at is null and expires_at > now() and last_used_at > now() - %s"
                " and (%s::timestamptz is null or (created_at, id) < (%s::timestamptz, %s::uuid))"
                " order by created_at desc, id desc limit %s",
                [user_id, self.limits.idle, at, at, last_id, limit + 1],
            )
        found = page(rows, limit, lambda r: [r["created_at"].isoformat(), str(r["id"])])
        return Page([{**r, "current": r["id"] == current} for r in found.items], found.next_cursor)

    def end_mine(self, user_id: UUID, current: UUID, session_id: UUID, ip: str) -> None:
        """Ends one of the person's own sessions. Another person's, or an unknown one, is simply not found."""
        actor = Actor("user", user_id, ip or None, current)
        with self._db.region_wide("session.end", actor, writable=True) as tx:
            ended = tx.execute(
                "update identity.sessions set ended_at = now(), end_reason = 'sign_out'"
                " where id = %s and user_id = %s and ended_at is null",
                [session_id, user_id],
            )
            if not ended:
                raise NO_SUCH_SESSION
            tx.audit("session.sign_out", "session", session_id, after={"end_reason": "sign_out"})

    def end_all_of(self, user_id: UUID, by: Actor, organization_id: UUID, reason: Literal["admin", "suspended"]) -> int:
        """An administrator signs a person out everywhere. The entry goes to the log of the administrator's
        organization, and the person's sessions end in every organization, as their sessions are their own."""
        with self._db.region_wide("member.end_sessions", by, writable=True) as tx:
            ended = end_sessions(tx, user_id, reason)
            tx.audit(
                "member.sign_out_everywhere",
                "user",
                user_id,
                after={"sessions_ended": ended, "end_reason": reason},
                organization_id=organization_id,
            )
        return ended

    def end_all_mine(self, user_id: UUID, current: UUID, ip: str) -> None:
        """Ends every session of the person, the one making the request too."""
        actor = Actor("user", user_id, ip or None, current)
        with self._db.region_wide("session.end", actor, writable=True) as tx:
            ended = end_sessions(tx, user_id, "sign_out")
            tx.audit("session.sign_out_everywhere", "user", user_id, after={"sessions_ended": ended})
