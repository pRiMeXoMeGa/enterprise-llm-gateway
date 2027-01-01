"""Provider subscriptions, accounts and their secrets.

A subscription is a contract with a provider; an account is one way into it: an address and a secret. The secret
goes straight to the vault, and the database keeps only where it is and its last four characters. It is never
returned, logged or written to the audit log.

- An address inside a private network is refused unless the account is marked as our own server, and the cloud
  machine's own key service always is (connection.py checks it again on every call).
- An account whose address the region does not list, or whose first test fails, is saved but switched off. It can
  only be switched on while its address is listed and it has a secret.
- A secret changes in three moves: the new one is tested, then becomes the active one while the old one becomes
  previous, and ten minutes later revoke_due switches the old one off in the vault. Calls that already read the
  old one keep working until then.
- Returning to an earlier secret needs a second person: not the one who saved it.
- Secrets are due to be changed after 90 days at most.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import SecretStr

from llm_control.connection import READY, Answer, ProviderCalls, Target
from llm_control.database import SYSTEM, Actor, Database, InUse, Taken, Transaction
from llm_control.permissions import NOT_FOUND
from llm_shared.errors import ApiError
from llm_shared.etag import etag_of, require_match
from llm_shared.pages import Page, cursor_id, decode_cursor, page
from llm_shared.region import Region, provider_address_refusal, provider_allowed_here
from llm_shared.secret_store import SecretNotFound, SecretRef, SecretStore

log = logging.getLogger(__name__)

LONGEST_ROTATION = timedelta(days=90)
OLD_SECRET_STAYS = timedelta(minutes=10)  # longer than the longest call, so a running call keeps its secret
SHORTEST_FOR_LAST_FOUR = 12  # a shorter secret would give away too much of itself


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "validation_failed", message, param=field, fields={field: message})


NO_PROVIDER = _invalid("provider_id", "There is no such provider.")
NO_SUBSCRIPTION = _invalid("subscription_id", "There is no such subscription in this organization.")
NO_OWNER = _invalid("owner_id", "Choose an active person of this organization.")
NEEDS_SECRET = _invalid("secret", "This account signs in with a key: add the key.")
NO_SECRET_HERE = _invalid("secret", "An account on the private network signs in without a key. Leave it out.")
PRIVATE_NEEDS_OWN = _invalid("sign_in_method", "Only an account marked as our own server may sign in without a key.")
PLAIN_NEEDS_KEYLESS = _invalid(
    "plain_http", "Only our own server that signs in without a key may be called without encryption."
)
NOT_READY = ApiError(
    422,
    "not_ready_yet",
    "Connections to this provider come in a later release. Use OpenAI, the test model or a server of our own.",
    param="connection_type",
)
BAD_ROTATE_BY = _invalid("rotate_by", "Choose a day from tomorrow to 90 days ahead.")
SECRET_NOT_WORKING = ApiError(
    422, "secret_not_working", "The provider did not accept this secret, so the old one stays.", param="secret"
)
NOT_ALLOWED_HERE = ApiError(
    409,
    "not_allowed_here",
    "This region does not list the account's address, so it stays switched off.",
    param="status",
)
NO_ACTIVE_SECRET = ApiError(409, "no_secret", "Add a secret before switching the account on.", param="status")
TEST_FIRST = ApiError(
    409, "test_first", "A new address switches the account off. Test it, then switch it on.", param="status"
)
SECOND_PERSON = ApiError(
    403, "second_person_needed", "Someone other than the person who saved this secret must return to it."
)
ALREADY_ACTIVE = ApiError(409, "already_active", "This secret is already the one in use.")
SUBSCRIPTION_IN_USE = ApiError(409, "in_use", "This subscription still has accounts. Remove them first.")
ACCOUNT_IN_USE = ApiError(409, "in_use", "Models are connected through this account. Remove them first.")


def _name_taken(what: str) -> ApiError:
    return ApiError(409, "name_taken", f"Another {what} already has this name.", param="name")


def _address_refused(message: str) -> ApiError:
    return _invalid("endpoint_host", message)


SUBSCRIPTION_KEYS = ("organization_id", "id", "provider_id", "name", "renews_on")
ACCOUNT_COLUMNS = (
    "subscription_id",
    "name",
    "connection_type",
    "sign_in_method",
    "is_self_hosted",
    "endpoint_host",
    "base_path",
    "owner_id",
    "status",
    "requests_per_minute",
    "tokens_per_minute",
    "plain_http",
)
# A change to any of these sends calls somewhere else: the account is switched off, and its secrets are taken away,
# so a saved secret is never sent to a place the person who saved it did not choose.
ADDRESS_FIELDS = frozenset(
    {"connection_type", "sign_in_method", "is_self_hosted", "endpoint_host", "base_path", "plain_http"}
)
CREDENTIAL_KEYS = (
    "organization_id",
    "id",
    "account_id",
    "last_four",
    "status",
    "created_by",
    "created_at",
    "rotate_by",
    "last_test_at",
    "last_test_ok",
    "restore_approved_by",
)
# The account with its active secret. The secret's address in the vault never leaves this module.
ACCOUNT_QUERY = (
    "select a.*, c.id as secret_id, c.vault_ref, c.last_four, c.created_at as secret_created_at, c.rotate_by,"
    " c.last_test_ok"
    " from gateway.provider_accounts a"
    " left join gateway.credential_versions c on c.account_id = a.id and c.status = 'active'"
)


UPDATE_ACCOUNT = (
    "update gateway.provider_accounts set subscription_id = %(subscription_id)s, name = %(name)s,"
    " connection_type = %(connection_type)s, sign_in_method = %(sign_in_method)s,"
    " is_self_hosted = %(is_self_hosted)s, endpoint_host = %(endpoint_host)s, base_path = %(base_path)s,"
    " owner_id = %(owner_id)s, status = %(status)s, requests_per_minute = %(requests_per_minute)s,"
    " tokens_per_minute = %(tokens_per_minute)s, plain_http = %(plain_http)s where id = %(id)s"
)


@dataclass(frozen=True)
class Connection:
    target: Target
    secret: SecretStr | None
    secret_off: bool  # the vault refuses the active secret
    is_on: bool
    allowed_here: bool
    provider_id: UUID
    owner_id: UUID
    name: str


# Stands for an active secret that the vault refuses, so the test says so instead of calling without it.
SWITCHED_OFF = SecretStr("")


def secret_name(account_id: UUID) -> str:
    return f"provider-account-{account_id}"


def last_four(secret: SecretStr) -> str | None:
    text = secret.get_secret_value()
    return text[-4:] if len(text) >= SHORTEST_FOR_LAST_FOUR else None


def _subscription_record(row: dict[str, Any]) -> dict[str, Any]:
    record = {k: row[k] for k in SUBSCRIPTION_KEYS}
    return {**record, "etag": etag_of(record)}


def _credential_record(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in CREDENTIAL_KEYS}


def _after_id(cursor: str | None) -> str | None:
    last = decode_cursor(cursor, 1)
    return cursor_id(last[0]) if last else None


def _target(row: dict[str, Any]) -> Target:
    return Target(
        row["connection_type"], row["endpoint_host"], row["base_path"], row["is_self_hosted"], row["plain_http"]
    )


class Providers:
    def __init__(
        self,
        db: Database,
        store: SecretStore,
        calls: ProviderCalls,
        region: Region,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._db, self._store, self._calls, self._region, self._today = db, store, calls, region, today

    @property
    def calls(self) -> ProviderCalls:
        """The checked calls to providers, for the model work."""
        return self._calls

    # Records ----------------------------------------------------------------------------------------------------

    def _allowed(self, row: dict[str, Any]) -> bool:
        own = row["is_self_hosted"]
        return provider_address_refusal(row["endpoint_host"], own_server=own) is None and provider_allowed_here(
            row["endpoint_host"], self._region, own_server=own
        )

    def _account_record(self, row: dict[str, Any]) -> dict[str, Any]:
        secret = None
        if row["secret_id"] is not None:
            secret = {
                "id": row["secret_id"],
                "last_four": row["last_four"],
                "created_at": row["secret_created_at"],
                "rotate_by": row["rotate_by"],
                "last_test_ok": row["last_test_ok"],
            }
        return {
            "organization_id": row["organization_id"],
            "id": row["id"],
            **{k: row[k] for k in ACCOUNT_COLUMNS},
            "allowed_here": self._allowed(row),
            "current_secret": secret,
        }

    def _account(self, tx: Transaction, account_id: UUID, *, lock: bool = False) -> dict[str, Any]:
        if lock:
            tx.row("select from gateway.provider_accounts where id = %s for update", [account_id])
        row = tx.row(ACCOUNT_QUERY + " where a.id = %s", [account_id])
        if row is None:
            raise NOT_FOUND
        return row

    # Providers --------------------------------------------------------------------------------------------------

    def list_providers(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select id, code, name, status_page_url from catalog.providers"
                " where (%(after)s::uuid is null or id > %(after)s::uuid) order by id limit %(limit)s",
                {"after": after, "limit": limit + 1},
            )
        return page(rows, limit, lambda r: [str(r["id"])])

    # Subscriptions ----------------------------------------------------------------------------------------------

    def list_subscriptions(self, org: UUID, actor: Actor, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                "select * from gateway.provider_subscriptions where (%(after)s::uuid is null or id > %(after)s::uuid)"
                " order by id limit %(limit)s",
                {"after": after, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_subscription_record(r) for r in found.items], found.next_cursor)

    def create_subscription(self, org: UUID, actor: Actor, fields: dict[str, Any]) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                if tx.row("select from catalog.providers where id = %s", [fields["provider_id"]]) is None:
                    raise NO_PROVIDER
                row = tx.row(
                    "insert into gateway.provider_subscriptions (organization_id, provider_id, name, renews_on)"
                    " values (%s, %s, %s, %s) returning *",
                    [org, fields["provider_id"], fields["name"], fields.get("renews_on")],
                )
                assert row is not None
                record = _subscription_record(row)
                tx.audit("subscription.create", "subscription", row["id"], after={k: row[k] for k in SUBSCRIPTION_KEYS})
        except Taken:
            raise _name_taken("subscription with this provider") from None
        return record

    def change_subscription(
        self, org: UUID, actor: Actor, subscription_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            with self._db.change(org, actor) as tx:
                row = tx.row("select * from gateway.provider_subscriptions where id = %s for update", [subscription_id])
                if row is None:
                    raise NOT_FOUND
                before = {k: row[k] for k in SUBSCRIPTION_KEYS}
                require_match(if_match, before)
                new = {**before, **changes}
                if tx.row("select from catalog.providers where id = %s", [new["provider_id"]]) is None:
                    raise NO_PROVIDER
                changed = tx.row(
                    "update gateway.provider_subscriptions set provider_id = %s, name = %s, renews_on = %s"
                    " where id = %s returning *",
                    [new["provider_id"], new["name"], new["renews_on"], subscription_id],
                )
                assert changed is not None
                tx.audit(
                    "subscription.change",
                    "subscription",
                    subscription_id,
                    before={k: before[k] for k in changes},
                    after={k: changed[k] for k in changes},
                )
        except Taken:
            raise _name_taken("subscription with this provider") from None
        return _subscription_record(changed)

    def remove_subscription(self, org: UUID, actor: Actor, subscription_id: UUID) -> None:
        try:
            with self._db.change(org, actor) as tx:
                row = tx.row("delete from gateway.provider_subscriptions where id = %s returning *", [subscription_id])
                if row is None:
                    raise NOT_FOUND
                tx.audit("subscription.remove", "subscription", subscription_id, before={"name": row["name"]})
        except InUse:
            raise SUBSCRIPTION_IN_USE from None

    # Accounts ---------------------------------------------------------------------------------------------------

    def list_accounts(
        self, org: UUID, actor: Actor, subscription_id: UUID | None, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            rows = tx.rows(
                ACCOUNT_QUERY + " where (%(subscription)s::uuid is null or a.subscription_id = %(subscription)s)"
                " and (%(after)s::uuid is null or a.id > %(after)s::uuid) order by a.id limit %(limit)s",
                {"subscription": subscription_id, "after": after, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([self._account_record(r) for r in found.items], found.next_cursor)

    def account(self, org: UUID, actor: Actor, account_id: UUID) -> dict[str, Any]:
        with self._db.read(org, actor) as tx:
            return self._account_record(self._account(tx, account_id))

    def _check_address(self, fields: dict[str, Any]) -> None:
        if fields["connection_type"] not in READY:
            raise NOT_READY
        if fields["sign_in_method"] == "private_network" and not fields["is_self_hosted"]:
            raise PRIVATE_NEEDS_OWN
        if fields["plain_http"] and not (fields["is_self_hosted"] and fields["sign_in_method"] == "private_network"):
            raise PLAIN_NEEDS_KEYLESS
        if (
            refusal := provider_address_refusal(fields["endpoint_host"], own_server=fields["is_self_hosted"])
        ) is not None:
            raise _address_refused(refusal)

    @staticmethod
    def _subscription(tx: Transaction, subscription_id: UUID) -> None:
        if tx.row("select from gateway.provider_subscriptions where id = %s", [subscription_id]) is None:
            raise NO_SUBSCRIPTION

    @staticmethod
    def _owner(tx: Transaction, user_id: UUID) -> None:
        found = tx.row("select from tenancy.organization_members where user_id = %s and status = 'active'", [user_id])
        if found is None:
            raise NO_OWNER

    def _rotate_by(self, wanted: date | None) -> date:
        today = self._today()
        if wanted is None:
            return today + LONGEST_ROTATION
        if not today < wanted <= today + LONGEST_ROTATION:
            raise BAD_ROTATE_BY
        return wanted

    async def create_account(
        self, org: UUID, actor: Actor, fields: dict[str, Any], secret: SecretStr | None
    ) -> dict[str, Any]:
        """Tests first, then saves. Async, because the test is a call to the provider; the rest runs in a thread."""
        self._check_address(fields)
        if fields["sign_in_method"] == "private_network" and secret is not None:
            raise NO_SECRET_HERE
        if fields["sign_in_method"] != "private_network" and secret is None:
            raise NEEDS_SECRET
        target = _target(fields)
        answer = await self._calls.test(target, secret)
        return await asyncio.to_thread(self._save_new_account, org, actor, fields, secret, answer)

    def _save_new_account(
        self, org: UUID, actor: Actor, fields: dict[str, Any], secret: SecretStr | None, answer: Answer
    ) -> dict[str, Any]:
        status = "active" if answer.is_working else "disabled"
        ref: SecretRef | None = None
        try:
            with self._db.change(org, actor) as tx:
                self._owner(tx, fields["owner_id"])
                self._subscription(tx, fields["subscription_id"])
                row = tx.row(
                    "insert into gateway.provider_accounts (organization_id, subscription_id, name, connection_type,"
                    " sign_in_method, is_self_hosted, endpoint_host, base_path, owner_id, status, requests_per_minute,"
                    " tokens_per_minute, plain_http) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                    " returning id",
                    [
                        org,
                        fields["subscription_id"],
                        fields["name"],
                        fields["connection_type"],
                        fields["sign_in_method"],
                        fields["is_self_hosted"],
                        fields["endpoint_host"],
                        fields["base_path"],
                        fields["owner_id"],
                        status,
                        fields.get("requests_per_minute"),
                        fields.get("tokens_per_minute"),
                        fields["plain_http"],
                    ],
                )
                assert row is not None
                account_id = row["id"]
                if secret is not None:
                    ref = self._store.put(secret_name(account_id), secret)
                    tx.execute(
                        "insert into gateway.credential_versions (organization_id, account_id, vault_ref, last_four,"
                        " created_by, rotate_by, last_test_at, last_test_ok)"
                        " values (%s, %s, %s, %s, %s, %s, now(), %s)",
                        [
                            org,
                            account_id,
                            str(ref),
                            last_four(secret),
                            actor.id,
                            self._rotate_by(None),
                            answer.is_working,
                        ],
                    )
                record = self._account_record(self._account(tx, account_id))
                tx.audit(
                    "provider_account.create",
                    "provider_account",
                    account_id,
                    after={**{k: record[k] for k in ACCOUNT_COLUMNS}, "secret_saved": secret is not None},
                    reason=None if answer.is_working else answer.message,
                )
        except Taken:
            self._withdraw(ref)
            raise _name_taken("account in this subscription") from None
        except BaseException:
            self._withdraw(ref)
            raise
        return record

    def _withdraw(self, ref: SecretRef | None) -> None:
        """A secret saved in the vault for a change that was then undone: it is switched off at once."""
        if ref is not None:
            with contextlib.suppress(SecretNotFound):
                self._store.disable(ref)

    def change_account(
        self, org: UUID, actor: Actor, account_id: UUID, if_match: str | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        taken: list[str] = []
        try:
            with self._db.change(org, actor) as tx:
                row = self._account(tx, account_id, lock=True)
                before = self._account_record(row)
                require_match(if_match, before)
                new = {**{k: row[k] for k in ACCOUNT_COLUMNS}, **changes}
                moving = any(new[k] != row[k] for k in ADDRESS_FIELDS & changes.keys())
                if moving:
                    self._check_address(new)
                    if changes.get("status") == "active":
                        raise TEST_FIRST
                    new["status"] = "disabled"
                    taken = self._take_secrets(tx, account_id)
                if "owner_id" in changes:
                    self._owner(tx, new["owner_id"])
                if new["status"] == "active" and before["status"] != "active":
                    if not self._allowed(new):
                        raise NOT_ALLOWED_HERE
                    if new["sign_in_method"] != "private_network" and row["secret_id"] is None:
                        raise NO_ACTIVE_SECRET
                if "subscription_id" in changes:
                    self._subscription(tx, new["subscription_id"])
                tx.execute(UPDATE_ACCOUNT, {**new, "id": account_id})
                after = self._account_record(self._account(tx, account_id))
                shown = sorted(changes.keys() | ({"status"} if after["status"] != before["status"] else set()))
                tx.audit(
                    "provider_account.change",
                    "provider_account",
                    account_id,
                    before={k: before[k] for k in shown},
                    after={**{k: after[k] for k in shown}, **({"secrets_removed": len(taken)} if taken else {})},
                )
        except Taken:
            raise _name_taken("account in this subscription") from None
        self._switch_off(taken)
        return after

    @staticmethod
    def _take_secrets(tx: Transaction, account_id: UUID) -> list[str]:
        """Removes every secret of the account. Returns where those still working are in the vault, to switch them
        off once the change is saved."""
        rows = tx.rows(
            "delete from gateway.credential_versions where account_id = %s returning vault_ref, status", [account_id]
        )
        return [r["vault_ref"] for r in rows if r["status"] != "revoked"]

    def _switch_off(self, refs: list[str]) -> None:
        """After the change is saved: a vault that does not answer leaves a secret that nothing points to any more,
        which no call can find, rather than a change half done. It is logged for the region's operators."""
        for ref in refs:
            try:
                self._withdraw(SecretRef.parse(ref))
            except Exception:
                log.exception("A provider secret could not be switched off in the vault", extra={"secret": ref})

    def remove_account(self, org: UUID, actor: Actor, account_id: UUID) -> None:
        try:
            with self._db.change(org, actor) as tx:
                row = self._account(tx, account_id, lock=True)
                refs = self._take_secrets(tx, account_id)
                tx.execute("delete from gateway.provider_accounts where id = %s", [account_id])
                tx.audit("provider_account.remove", "provider_account", account_id, before={"name": row["name"]})
        except InUse:
            raise ACCOUNT_IN_USE from None
        self._switch_off(refs)

    # The connection test ----------------------------------------------------------------------------------------

    async def test_account(self, org: UUID, actor: Actor, account_id: UUID) -> Answer:
        target, secret = await asyncio.to_thread(self._for_test, org, actor, account_id)
        if secret is SWITCHED_OFF:
            answer = Answer(False, "The secret is switched off in the vault. Save a new one.")
        else:
            answer = await self._calls.test(target, secret)
        await asyncio.to_thread(self._save_test, org, actor, account_id, answer)
        return answer

    def connection(self, org: UUID, actor: Actor, account_id: UUID) -> Connection:
        """How to reach an account, for the model work: its address, its active secret, and whether it may be
        used now. Raises NOT_FOUND for an account of another organization."""
        target, secret = self._for_test(org, actor, account_id)
        with self._db.read(org, actor) as tx:
            row = self._account(tx, account_id)
            sub = tx.row(
                "select provider_id from gateway.provider_subscriptions where id = %s", [row["subscription_id"]]
            )
        assert sub is not None
        return Connection(
            target,
            None if secret is SWITCHED_OFF else secret,
            secret_off=secret is SWITCHED_OFF,
            is_on=row["status"] == "active",
            allowed_here=self._allowed(row),
            provider_id=sub["provider_id"],
            owner_id=row["owner_id"],
            name=row["name"],
        )

    def _for_test(self, org: UUID, actor: Actor, account_id: UUID) -> tuple[Target, SecretStr | None]:
        """The account's address and its active secret; SWITCHED_OFF when the vault refuses that secret."""
        with self._db.read(org, actor) as tx:
            row = self._account(tx, account_id)
        if row["vault_ref"] is None:
            return _target(row), None
        try:
            return _target(row), self._store.get(SecretRef.parse(row["vault_ref"]))
        except SecretNotFound:  # also SecretDisabled
            return _target(row), SWITCHED_OFF

    def _save_test(self, org: UUID, actor: Actor, account_id: UUID, answer: Answer) -> None:
        with self._db.change(org, actor) as tx:
            row = self._account(tx, account_id, lock=True)
            tx.execute(
                "update gateway.credential_versions set last_test_at = now(), last_test_ok = %s"
                " where account_id = %s and status = 'active'",
                [answer.is_working, account_id],
            )
            switched_off = row["status"] == "active" and not self._allowed(row)
            if switched_off:
                tx.execute("update gateway.provider_accounts set status = 'disabled' where id = %s", [account_id])
            tx.audit(
                "provider_account.test",
                "provider_account",
                account_id,
                after={"is_working": answer.is_working, **({"status": "disabled"} if switched_off else {})},
                reason=answer.message,
            )

    # Secrets ----------------------------------------------------------------------------------------------------

    def list_credentials(
        self, org: UUID, actor: Actor, account_id: UUID, limit: int, cursor: str | None
    ) -> Page[dict[str, Any]]:
        after = _after_id(cursor)
        with self._db.read(org, actor) as tx:
            self._account(tx, account_id)
            rows = tx.rows(
                "select * from gateway.credential_versions where account_id = %(account)s"
                " and (%(after)s::uuid is null or id > %(after)s::uuid) order by id limit %(limit)s",
                {"account": account_id, "after": after, "limit": limit + 1},
            )
        found = page(rows, limit, lambda r: [str(r["id"])])
        return Page([_credential_record(r) for r in found.items], found.next_cursor)

    async def save_credential(
        self, org: UUID, actor: Actor, account_id: UUID, secret: SecretStr, rotate_by: date | None
    ) -> dict[str, Any]:
        """Move 1: test the new secret. Move 2: save it and switch over. Move 3 is revoke_due, ten minutes later."""
        when = self._rotate_by(rotate_by)
        target = await asyncio.to_thread(self._target_of, org, actor, account_id)
        if target.connection_type not in READY:
            raise NOT_READY
        answer = await self._calls.test(target, secret)
        if not answer.is_working:
            raise SECRET_NOT_WORKING
        return await asyncio.to_thread(self._switch_to_new, org, actor, account_id, secret, when)

    def _target_of(self, org: UUID, actor: Actor, account_id: UUID) -> Target:
        with self._db.read(org, actor) as tx:
            row = self._account(tx, account_id)
        if row["sign_in_method"] == "private_network":
            raise NO_SECRET_HERE
        return _target(row)

    def _switch_to_new(
        self, org: UUID, actor: Actor, account_id: UUID, secret: SecretStr, when: date
    ) -> dict[str, Any]:
        ref: SecretRef | None = None
        try:
            with self._db.change(org, actor) as tx:
                self._account(tx, account_id, lock=True)
                ref = self._store.put(secret_name(account_id), secret)
                old = self._retire_active(tx, account_id)
                row = tx.row(
                    "insert into gateway.credential_versions (organization_id, account_id, vault_ref, last_four,"
                    " created_by, rotate_by, last_test_at, last_test_ok) values (%s, %s, %s, %s, %s, %s, now(), true)"
                    " returning *",
                    [org, account_id, str(ref), last_four(secret), actor.id, when],
                )
                assert row is not None
                record = _credential_record(row)
                tx.audit(
                    "credential.save",
                    "credential",
                    row["id"],
                    before={"active": old},
                    after={"active": row["id"], "last_four": record["last_four"], "rotate_by": when},
                )
        except BaseException:
            self._withdraw(ref)
            raise
        return record

    @staticmethod
    def _retire_active(tx: Transaction, account_id: UUID) -> UUID | None:
        """The active secret becomes previous: still readable for running calls, until revoke_due."""
        old = tx.row(
            "update gateway.credential_versions set status = 'previous', replaced_at = now()"
            " where account_id = %s and status = 'active' returning id",
            [account_id],
        )
        return None if old is None else old["id"]

    async def restore_credential(
        self, org: UUID, actor: Actor, account_id: UUID, credential_id: UUID, reason: str
    ) -> dict[str, Any]:
        target, ref = await asyncio.to_thread(self._for_restore, org, actor, account_id, credential_id)
        await asyncio.to_thread(self._store.enable, ref)
        try:
            answer = await self._calls.test(target, await asyncio.to_thread(self._store.get, ref))
            if not answer.is_working:
                raise SECRET_NOT_WORKING
            return await asyncio.to_thread(self._restore, org, actor, account_id, credential_id, reason)
        except BaseException:
            # Back as it was: switched off, unless it is still previous and running calls may use it.
            await asyncio.to_thread(self._switch_off_unless_in_use, org, actor, credential_id, ref)
            raise

    def _for_restore(self, org: UUID, actor: Actor, account_id: UUID, credential_id: UUID) -> tuple[Target, SecretRef]:
        with self._db.read(org, actor) as tx:
            account = self._account(tx, account_id)
            row = tx.row(
                "select * from gateway.credential_versions where id = %s and account_id = %s",
                [credential_id, account_id],
            )
        if row is None:
            raise NOT_FOUND
        if row["status"] == "active":
            raise ALREADY_ACTIVE
        if row["created_by"] == actor.id:
            raise SECOND_PERSON
        return _target(account), SecretRef.parse(row["vault_ref"])

    def _switch_off_unless_in_use(self, org: UUID, actor: Actor, credential_id: UUID, ref: SecretRef) -> None:
        with self._db.read(org, actor) as tx:
            row = tx.row("select status from gateway.credential_versions where id = %s", [credential_id])
        if row is None or row["status"] == "revoked":
            self._withdraw(ref)

    def _restore(self, org: UUID, actor: Actor, account_id: UUID, credential_id: UUID, reason: str) -> dict[str, Any]:
        with self._db.change(org, actor) as tx:
            self._account(tx, account_id, lock=True)
            row = tx.row(
                "select * from gateway.credential_versions where id = %s and account_id = %s for update",
                [credential_id, account_id],
            )
            if row is None:
                raise NOT_FOUND
            if row["status"] == "active":
                raise ALREADY_ACTIVE
            if row["status"] == "revoked":
                # The clean-up loop may have switched it off while it was being tested. The row is locked now,
                # so it cannot happen again before this is saved.
                self._store.enable(SecretRef.parse(row["vault_ref"]))
            old = self._retire_active(tx, account_id)
            restored = tx.row(
                "update gateway.credential_versions set status = 'active', replaced_at = null,"
                " restore_approved_by = %s, last_test_at = now(), last_test_ok = true where id = %s returning *",
                [actor.id, credential_id],
            )
            assert restored is not None
            tx.audit(
                "credential.restore",
                "credential",
                credential_id,
                before={"active": old, "status": row["status"]},
                after={"active": credential_id, "status": "active"},
                reason=reason,
            )
        return _credential_record(restored)

    # Move 3: the old secret is switched off ---------------------------------------------------------------------

    def _revoke(self, org: UUID, credential_id: UUID, cutoff: datetime) -> int:
        with self._db.change(org, SYSTEM) as tx:
            row = tx.row(
                "select * from gateway.credential_versions where id = %s and status = 'previous'"
                " and replaced_at <= %s for update skip locked",
                [credential_id, cutoff],
            )
            if row is None:
                return 0  # restored meanwhile, or another copy of Control is on it
            self._withdraw(SecretRef.parse(row["vault_ref"]))
            tx.execute("update gateway.credential_versions set status = 'revoked' where id = %s", [row["id"]])
            tx.audit(
                "credential.revoke",
                "credential",
                row["id"],
                before={"status": "previous"},
                after={"status": "revoked"},
                reason="The old secret was switched off ten minutes after it was replaced.",
            )
        return 1

    def revoke_due(self, now: datetime | None = None) -> int:
        """Switches off, in the vault, every replaced secret whose ten minutes are over. Returns how many."""
        cutoff = (now or datetime.now(UTC)) - OLD_SECRET_STAYS
        with self._db.region_wide("credentials.revoke_due", SYSTEM) as tx:
            due = tx.rows("select organization_id, id from gateway.credentials_due(%s)", [cutoff])
        done = 0
        for found in due:
            # One secret the vault cannot switch off is tried again next minute; it never holds up the others.
            try:
                done += self._revoke(found["organization_id"], found["id"], cutoff)
            except Exception:
                log.exception("An old provider secret could not be switched off", extra={"credential": found["id"]})
        if done:
            log.info("Old provider secrets switched off", extra={"count": done})
        return done
