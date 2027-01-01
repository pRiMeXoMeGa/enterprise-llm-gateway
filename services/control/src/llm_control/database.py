"""The only way into the database for Control, the Worker and Reporting.

    with db.read(organization_id, actor) as tx:      # read only: the database refuses any change
        projects = tx.rows("select id, name from tenancy.projects")
    with db.change(organization_id, actor) as tx:    # saved only together with its audit entry
        tx.execute("update tenancy.projects set name = %s where id = %s", [name, project_id])
        tx.audit("project.change", "project", project_id, before=old, after=new)

Every transaction sets app.organization_id and app.user_id for itself only, so row-level security shows one
organization and a reused connection keeps nothing. There is no transaction without an organization, except
work across the whole region, which must be named in REGION_WIDE together with the logins allowed to do it.

The connections are normal ones, used from threads: psycopg's async mode does not work with the Windows
event loop. FastAPI runs plain `def` endpoints in threads, so they can use this directly.
"""

import asyncio
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import Any, Literal, LiteralString, cast
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg.types.range import Range
from redis.asyncio import Redis
from sqlalchemy.pool import QueuePool

from llm_control.settings import LoginSettings
from llm_shared import valkey
from llm_shared.health import Check
from llm_shared.logs import clean

log = logging.getLogger(__name__)

type Query = LiteralString | sql.SQL | sql.Composed
# Told, after a change is saved, which organizations it changed. None: something of the whole region changed.
type AfterChange = Callable[[set[UUID | None]], None]
# Publishing a settings version is itself a change, but it changes no setting.
NOT_A_SETTING = frozenset({"settings_release"})
type Params = Sequence[Any] | dict[str, Any]

# Work across the whole region, by name, and the only logins that may do it.
REGION_WIDE: dict[str, frozenset[str]] = {
    # The start check: compares the region row, approved locations and provider addresses with the region file,
    # and writes the region row on the first start.
    "region.start_check": frozenset({"app_platform"}),
    # The Worker copies the newest fingerprint of every audit log to a separate place, every hour.
    "audit.copy_fingerprints": frozenset({"app_worker"}),
    # Control switches off, in the vault, old provider secrets ten minutes after they were replaced. It finds them
    # through gateway.credentials_due, which shows only where they are, and changes each in its own organization.
    "credentials.revoke_due": frozenset({"app_control"}),
    # The model catalog that comes with a release, loaded at each start: only what is missing is added.
    "catalog.load": frozenset({"app_platform"}),
    # The model catalog is the same for the whole region, and every signed-in person may read it.
    "catalog.read": frozenset({"app_control"}),
    # The platform owner's catalog, the models each organization may use, and public prices.
    "region.catalog": frozenset({"app_platform"}),
    "region.organization_models": frozenset({"app_platform"}),
    "region.prices": frozenset({"app_platform"}),
    # Exchange rates, for showing amounts in each organization's currency. The same for the whole region.
    "region.exchange_rates": frozenset({"app_platform"}),
    # Accounts with email and password. People do not belong to an organization, so this work spans the region.
    "account.sign_up": frozenset({"app_sign_in"}),
    "account.verify_email": frozenset({"app_sign_in"}),
    "account.sign_in": frozenset({"app_sign_in"}),
    "account.sign_out": frozenset({"app_sign_in"}),
    "account.forgot_password": frozenset({"app_sign_in"}),
    "account.reset_password": frozenset({"app_sign_in"}),
    # Sessions and the person's own account. A session belongs to a person, not to an organization.
    "session.check": frozenset({"app_sign_in"}),
    "session.refresh": frozenset({"app_sign_in"}),
    "session.list": frozenset({"app_sign_in"}),
    "session.end": frozenset({"app_sign_in"}),
    "me.read": frozenset({"app_sign_in"}),
    "me.change": frozenset({"app_sign_in"}),
    "me.change_password": frozenset({"app_sign_in"}),
    # The second step and the first setup of a region.
    "account.second_step": frozenset({"app_sign_in"}),
    "me.confirm": frozenset({"app_sign_in"}),
    "me.second_steps": frozenset({"app_sign_in"}),
    "setup.link": frozenset({"app_sign_in"}),
    "setup.first_owner": frozenset({"app_sign_in"}),
    "setup.emergency_account": frozenset({"app_sign_in"}),
    # Microsoft sign-in: approved tenants are found before the organization is known.
    "account.microsoft_sign_in": frozenset({"app_sign_in"}),
    "me.link_microsoft": frozenset({"app_sign_in"}),
    # What a person may do in an organization: platform owners act in every organization.
    "access.permissions": frozenset({"app_sign_in"}),
    # Joining an organization from an invitation: the person is not a member yet.
    "me.accept_invitation": frozenset({"app_sign_in"}),
    # Signing a person out everywhere, or when suspended: a session belongs to the person, not to one organization.
    "member.end_sessions": frozenset({"app_sign_in"}),
    # Platform owner pages: organizations, their totals, and the region's approved locations.
    "region.organizations": frozenset({"app_platform"}),
    "region.locations": frozenset({"app_platform"}),
}


@dataclass(frozen=True)
class Actor:
    """Who makes a change, and from where. It goes into every audit entry."""

    kind: Literal["user", "service_account", "system"]
    id: UUID | None = None
    ip_address: str | None = None
    session_id: UUID | None = None

    def __post_init__(self) -> None:
        if (self.kind == "system") != (self.id is None):
            raise ValueError("A person or service account needs an ID; the system has none.")


SYSTEM = Actor("system")


# The database cannot be reached, or the connection broke. Other code catches this, never psycopg itself.
Unreachable = psycopg.OperationalError
# A row that must be unique already exists, perhaps in another organization that row-level security hides.
Taken = psycopg.errors.UniqueViolation
# A row that another row still points to, or a reference to a row that does not exist.
InUse = psycopg.errors.ForeignKeyViolation
# Two periods of the same thing would overlap, and an exclusion rule of the table refused the row.
Overlaps = psycopg.errors.ExclusionViolation
# A period as the database keeps it, such as the time a price is valid.
Period = Range


def json_value(value: object) -> Jsonb:
    """A value for a jsonb column, kept as it is."""
    return Jsonb(value)


def with_columns(template: LiteralString, columns: Sequence[str]) -> sql.Composed:
    """A query whose column names the code chose from a fixed list: `{names}` becomes the names and `{values}`
    one placeholder for each, both with a comma before each, so a template may already hold other columns."""
    return sql.SQL(template).format(
        names=sql.SQL("").join(sql.SQL(", ") + sql.Identifier(c) for c in columns),
        values=sql.SQL("").join(sql.SQL(", ") + sql.Placeholder() for _ in columns),
    )


class MissingAudit(Exception):
    """A change without an audit entry. It is undone."""


class Transaction:
    def __init__(self, connection: psycopg.Connection, organization_id: UUID | None, actor: Actor, writable: bool):
        self._connection = connection
        self.organization_id = organization_id
        self.actor = actor
        self.writable = writable
        self._audited = False
        self.changed: set[UUID | None] = set()

    def rows(self, query: Query, params: Params = ()) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    def row(self, query: Query, params: Params = ()) -> dict[str, Any] | None:
        found = self.rows(query, params)
        return found[0] if found else None

    def execute(self, query: Query, params: Params = ()) -> int:
        """Runs a statement without a result. Returns the number of rows it changed."""
        with self._connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.rowcount

    def audit(
        self,
        action: str,
        resource_kind: str,
        resource_id: object = None,
        *,
        before: object = None,
        after: object = None,
        reason: str | None = None,
        is_write: bool = True,
        succeeded: bool = True,
        actor: Actor | None = None,
        organization_id: UUID | None = None,
    ) -> None:
        """Writes the audit entry in this transaction, so it is saved together with the change or not at all.

        Values whose name says they hold a secret or a prompt are removed, the same way the logs do it.
        actor is for work that learns who acts only inside the transaction, such as a renewal found by its token.
        organization_id is for work across the region that changes one organization, such as a Microsoft sign-in
        that adds a member or a role: the entry then belongs to that organization's own log.
        """
        a = actor or self.actor
        if is_write and succeeded and resource_kind not in NOT_A_SETTING:
            self.changed.add(organization_id or self.organization_id)
        self.execute(
            "insert into ops.audit_events (organization_id, actor_kind, actor_id, action, is_write, succeeded,"
            " resource_kind, resource_id, before_value, after_value, reason, ip_address, session_id)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                organization_id or self.organization_id,
                a.kind,
                a.id,
                action,
                is_write,
                succeeded,
                resource_kind,
                None if resource_id is None else str(resource_id),
                _json(before),
                _json(after),
                reason,
                a.ip_address,
                a.session_id,
            ],
        )
        self._audited = True

    def _finish(self) -> None:
        # The database gives a transaction an ID the moment it writes or locks a row, so nothing escapes this.
        wrote = self._connection.execute("select pg_current_xact_id_if_assigned() is not null").fetchone()
        if wrote and wrote[0] and not self._audited:
            raise MissingAudit("A change was made without an audit entry, so it was undone.")


def _json(value: object) -> Jsonb | None:
    if value is None:
        return None
    plain = json.loads(json.dumps(value, default=str))  # IDs, times and exact amounts become text
    return Jsonb(clean(plain))


class Database:
    """A pool of connections for one login. Each part of Control uses its own login."""

    def __init__(self, settings: LoginSettings, *, size: int = 5) -> None:
        self.login = settings.database_user

        def connect() -> psycopg.Connection:
            return psycopg.connect(
                host=settings.database_host,
                port=settings.database_port,
                dbname=settings.database_name,
                user=settings.database_user,
                password=settings.database_password.get_secret_value(),
                autocommit=True,  # every transaction is opened on purpose, below
                connect_timeout=5,
                options="-c statement_timeout=30s",
            )

        self._pool = QueuePool(
            cast(Any, connect), pool_size=size, max_overflow=size, timeout=10, recycle=1800, reset_on_return="rollback"
        )
        self._after_change: list[AfterChange] = []

    def after_change(self, tell: AfterChange) -> None:
        """Tells `tell` about every saved change, after it is saved. So published settings follow each change."""
        self._after_change.append(tell)

    def read(self, organization_id: UUID, actor: Actor) -> AbstractContextManager[Transaction]:
        return self._open(_needs(organization_id), actor, writable=False)

    def change(self, organization_id: UUID, actor: Actor) -> AbstractContextManager[Transaction]:
        return self._open(_needs(organization_id), actor, writable=True)

    def region_wide(self, work: str, actor: Actor, *, writable: bool = False) -> AbstractContextManager[Transaction]:
        if work not in REGION_WIDE:
            raise ValueError(f"{work!r} is not named in REGION_WIDE, so it cannot run across the whole region.")
        if self.login not in REGION_WIDE[work]:
            raise PermissionError(f"The login {self.login} may not do {work!r}.")
        return self._open(None, actor, writable=writable)

    @contextmanager
    def _open(self, organization_id: UUID | None, actor: Actor, *, writable: bool) -> Iterator[Transaction]:
        pooled = self._pool.connect()
        try:
            connection = cast(psycopg.Connection, pooled.dbapi_connection)
            with connection.transaction():
                connection.execute("set transaction read write" if writable else "set transaction read only")
                user = actor.id if actor.kind == "user" else None
                # true: the values last only until this transaction ends.
                connection.execute(
                    "select set_config('app.organization_id', %s, true), set_config('app.user_id', %s, true)",
                    [str(organization_id or ""), str(user or "")],
                )
                tx = Transaction(connection, organization_id, actor, writable)
                yield tx
                if writable:
                    tx._finish()
        except psycopg.OperationalError:
            pooled.invalidate()  # a broken connection is never handed out again
            raise
        finally:
            pooled.close()
        if tx.changed:
            for tell in self._after_change:
                try:
                    tell(tx.changed)
                except Exception:  # the change is saved; the periodic check publishes it later
                    log.exception("Could not pass on a saved change")

    def ping(self) -> None:
        """For the readiness check: the login works. It touches no table."""
        with self._open(None, SYSTEM, writable=False) as tx:
            tx.rows("select 1")

    def close(self) -> None:
        self._pool.dispose()


def _needs(organization_id: object) -> UUID:
    if not isinstance(organization_id, UUID):
        raise TypeError("A transaction needs the organization it works for.")
    return organization_id


def login_check(db: Database) -> Check:
    async def run() -> None:
        await asyncio.to_thread(db.ping)

    return run


def readiness(db: Database, store: Redis) -> dict[str, Check]:
    """A part of Control is ready when its own database login and Valkey both answer."""
    return {"database": login_check(db), "valkey": valkey.ping_check(store)}
