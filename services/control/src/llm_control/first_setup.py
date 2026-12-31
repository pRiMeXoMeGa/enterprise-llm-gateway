"""The first setup of a new region, which starts with no accounts and never with a default password.

1. A command on the server makes a link that works once, for one hour (setup_link.py). It refuses once a
   platform owner exists, and a new link replaces an older one that was not used.
2. The person opens the link and creates their own account, which becomes the first platform owner.
3. They add a second step: an authenticator app. Until then, their session can do nothing else.
4. They name an emergency account, held by another trusted person, who gets a link to choose a password and
   then must add a second step too. Setup is finished only now: finished() says so.
"""

import secrets
from datetime import datetime, timedelta
from typing import LiteralString
from uuid import UUID

from llm_control.accounts import CHOOSE_PASSWORD_LINK, Accounts, Outgoing, is_short, new_link
from llm_control.database import SYSTEM, Actor, Database, Transaction
from llm_control.passwords import hash_password
from llm_control.sessions import Opened, SessionLimits, open_session
from llm_control.tokens import LINK_REFUSED, fingerprint
from llm_shared.errors import ApiError

SETUP_LINK = timedelta(hours=1)
EMAIL_TAKEN = ApiError(409, "email_taken", "This email address already has an account. Use another one.", param="email")
NOT_A_PLATFORM_OWNER = ApiError(403, "not_allowed", "Only a platform owner may do this.")


def _lock(tx: Transaction) -> None:
    """Two setups at the same moment wait for each other, so there is never a second first owner."""
    tx.execute("select pg_advisory_xact_lock(hashtextextended('first_setup', 0))")


def _owner_exists(tx: Transaction) -> bool:
    found = tx.row("select exists (select from identity.platform_owners) as found")
    return bool(found and found["found"])


def _email_taken(tx: Transaction, email: str) -> bool:
    tx.execute("select pg_advisory_xact_lock(hashtextextended('login_email:' || lower(%s), 0))", [email])
    found = tx.row("select exists (select from identity.password_logins where login_email = %s) as found", [email])
    return bool(found and found["found"])


# Whether the region's first setup is finished: a platform owner with a working second step, and an emergency
# account. The one place this is decided.
SETUP_FINISHED = (
    "select exists (select from identity.platform_owners o where not o.is_emergency_account"
    " and exists (select from identity.second_factors f where f.user_id = o.user_id"
    " and f.confirmed_at is not null))"
    " and exists (select from identity.platform_owners where is_emergency_account) as done"
)


class FirstSetup:
    def __init__(self, db: Database, accounts: Accounts, limits: SessionLimits, region: str) -> None:
        self._db = db
        self._accounts = accounts
        self._limits = limits
        self.region = region

    def new_link(self) -> str | None:
        """A new setup link, or None when a platform owner already exists."""
        token = secrets.token_urlsafe(32)
        with self._db.region_wide("setup.link", SYSTEM, writable=True) as tx:
            _lock(tx)
            if _owner_exists(tx):
                tx.audit("setup.link", "region", self.region, succeeded=False, reason="A platform owner exists")
                return None
            # The database keeps one unused link at most: a new one replaces it, whether or not it ran out.
            replaced = tx.execute("delete from identity.setup_links where used_at is null")
            tx.execute(
                "insert into identity.setup_links (token_hash, expires_at) values (%s, now() + %s)",
                [fingerprint(token), SETUP_LINK],
            )
            tx.audit("setup.link", "region", self.region, after={"works_for_minutes": 60, "replaced_older": replaced})
        return token

    def _open_link(self, tx: Transaction, token: str, *, lock: bool) -> datetime:
        query: LiteralString = (
            "select expires_at from identity.setup_links"
            " where token_hash = %s and used_at is null and expires_at > now()"
        )
        found = tx.row(query + " for update" if lock else query, [fingerprint(token)])
        if found is None or _owner_exists(tx):
            raise LINK_REFUSED
        expires: datetime = found["expires_at"]
        return expires

    def check_link(self, token: str) -> datetime:
        """When the link stops working. Refused like any link once it is used, too old, or an owner exists."""
        with self._db.region_wide("setup.link", SYSTEM) as tx:
            return self._open_link(tx, token, lock=False)

    def create_owner(
        self, token: str, display_name: str, email: str, password: str, ip: str, device: str | None
    ) -> Opened:
        """Uses up the link and signs the new platform owner in. Their second step comes next."""
        if problem := self._accounts.password_problem(password, email, display_name):
            raise ApiError(422, "password_not_accepted", problem, param="password", fields={"password": problem})
        new_hash = hash_password(password)
        with self._db.region_wide("setup.first_owner", Actor("system", ip_address=ip or None), writable=True) as tx:
            _lock(tx)
            self._open_link(tx, token, lock=True)
            if _email_taken(tx, email):
                raise EMAIL_TAKEN
            user = tx.row(
                "insert into identity.users (display_name, contact_email, status) values (%s, %s, 'active')"
                " returning id",
                [display_name, email],
            )
            assert user is not None
            user_id: UUID = user["id"]
            # The address is taken as confirmed: whoever runs the server made the link for this person.
            tx.execute(
                "insert into identity.password_logins"
                " (user_id, login_email, password_hash, verified_at, short_password)"
                " values (%s, %s, %s, now(), %s)",
                [user_id, email, new_hash, is_short(password)],
            )
            tx.execute("insert into identity.platform_owners (user_id) values (%s)", [user_id])
            tx.execute(
                "update identity.setup_links set used_at = now(), owner_id = %s where token_hash = %s",
                [user_id, fingerprint(token)],
            )
            opened = open_session(tx, self._limits, user_id, "password", device, ip)
            actor = Actor("user", user_id, ip or None, opened.session_id)
            tx.audit("setup.first_owner", "user", user_id, after={"platform_owner": True}, actor=actor)
            return opened

    def create_emergency_account(
        self, owner_id: UUID, session_id: UUID, display_name: str, email: str, ip: str
    ) -> Outgoing:
        """A platform owner names an emergency account. The other person gets a link to choose a password."""
        unusable = hash_password(secrets.token_urlsafe(32))  # nobody knows it: the link chooses the real one
        actor = Actor("user", owner_id, ip or None, session_id)
        with self._db.region_wide("setup.emergency_account", actor, writable=True) as tx:
            owner = tx.row("select 1 from identity.platform_owners where user_id = %s", [owner_id])
            if owner is None:
                raise NOT_A_PLATFORM_OWNER
            if _email_taken(tx, email):
                raise EMAIL_TAKEN
            user = tx.row(
                "insert into identity.users (display_name, contact_email) values (%s, %s) returning id",
                [display_name, email],
            )
            assert user is not None
            user_id: UUID = user["id"]
            # Confirmed from the start: a sign-up with this address then gets "you already have an account", and only
            # the link below can set the password. Otherwise a stranger's sign-up link could set it first.
            tx.execute(
                "insert into identity.password_logins (user_id, login_email, password_hash, verified_at)"
                " values (%s, %s, %s, now())",
                [user_id, email, unusable],
            )
            tx.execute(
                "insert into identity.platform_owners (user_id, is_emergency_account, granted_by)"
                " values (%s, true, %s)",
                [user_id, owner_id],
            )
            token = new_link(tx, user_id, "choose_password", CHOOSE_PASSWORD_LINK)
            tx.audit("setup.emergency_account", "user", user_id, after={"display_name": display_name})
            return Outgoing("choose_password", email, token)

    def finished(self) -> bool:
        """A platform owner with a working second step, and an emergency account. Platform work waits for it."""
        with self._db.region_wide("setup.link", SYSTEM) as tx:
            found = tx.row(SETUP_FINISHED)
        return bool(found and found["done"])
