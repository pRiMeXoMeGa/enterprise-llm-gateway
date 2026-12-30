"""The second step: authenticator apps and recovery codes, with the sign-in login.

- An app's secret is encrypted with a key from the region's secret store (AES-256-GCM). The database holds only
  the encrypted secret and which version of the key was used. Recovery codes are stored as fingerprints.
- A new app works only once a code from it was entered. The first app comes with ten recovery codes.
- A code is checked with the app's row locked, and its time step is saved, so the same code never works twice,
  also not when it is sent twice at the same moment. A recovery code is switched off as it is used.
- Platform owners, administrators and members of an organization that asks for it must have a second step.
  They cannot remove their last one. Nor can anyone whose password is shorter than 15 characters, which is only
  allowed with a second step.
"""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any, LiteralString
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from llm_control.app_codes import matching_step, new_recovery_codes, new_secret, normal_recovery_code, setup_address
from llm_control.database import Actor, Database, Transaction
from llm_shared.errors import ApiError
from llm_shared.pages import Page, decode_cursor, page
from llm_shared.secret_store import SecretRef, SecretStore

KEY_NAME = "second-step-key"  # the secret store's name for the key that encrypts app secrets

# Who must have a second step. %(user)s names the person.
NEEDS_SECOND_STEP: LiteralString = (
    "(exists (select from identity.platform_owners o where o.user_id = %(user)s)"
    " or exists (select from tenancy.organization_members m join tenancy.organizations g on g.id = m.organization_id"
    " where m.user_id = %(user)s and m.status = 'active' and g.status = 'active' and (g.require_second_factor"
    " or exists (select from tenancy.role_assignments r where r.organization_id = m.organization_id"
    " and r.user_id = m.user_id and r.role_code like '%%\\_admin'"
    " and (r.expires_at is null or r.expires_at > now())))))"
)
HAS_SECOND_STEP: LiteralString = (
    "exists (select from identity.second_factors f where f.user_id = %(user)s and f.confirmed_at is not null)"
)

CODE_WRONG = ApiError(400, "code_wrong", "This code is not right. Codes change every 30 seconds.", param="code")
NO_SUCH_APP = ApiError(404, "not_found", "Nothing was found at this address.")
LAST_ONE_NEEDED = ApiError(
    409, "second_step_required", "Your account must keep a second step. Add another app before removing this one."
)
PASSWORD_TOO_SHORT = ApiError(
    409,
    "password_too_short",
    "Your password is shorter than 15 characters, which is allowed only with a second step."
    " Choose a longer password before removing your last app.",
)
PASSKEYS_LATER = ApiError(
    422, "kind_not_available", "Passkeys come in a later release. Use an authenticator app.", param="kind"
)


@dataclass(frozen=True)
class NewApp:
    id: UUID
    setup_address: str
    recovery_codes: list[str]  # empty when the person already has a working app, and so their codes


def needs_second_step(tx: Transaction, user_id: UUID) -> bool:
    found = tx.row(f"select {NEEDS_SECOND_STEP} as needs", {"user": user_id})
    return bool(found and found["needs"])


def has_second_step(tx: Transaction, user_id: UUID) -> bool:
    found = tx.row(f"select {HAS_SECOND_STEP} as has", {"user": user_id})
    return bool(found and found["has"])


def _recovery_fingerprint(user_id: UUID, given: str) -> bytes:
    return hashlib.sha256(user_id.bytes + normal_recovery_code(given).encode()).digest()


class SecondSteps:
    def __init__(self, db: Database, store: SecretStore, region: str) -> None:
        self._db = db
        self._store = store
        self._issuer = f"LLM Gateway ({region})"  # shown in the app beside the code

    # The key -------------------------------------------------------------------------------------------------

    def _key(self) -> tuple[SecretRef, bytes]:
        """The newest key, made on first use. Older versions stay readable for the apps that use them."""
        versions = self._store.versions(KEY_NAME)
        if versions:
            ref = versions[0]
        else:
            ref = self._store.put(KEY_NAME, SecretStr(base64.b64encode(AESGCM.generate_key(bit_length=256)).decode()))
        return ref, base64.b64decode(self._store.get(ref).get_secret_value())

    def _encrypt(self, app_id: UUID, secret: bytes) -> tuple[bytes, str]:
        ref, key = self._key()
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(key).encrypt(nonce, secret, app_id.bytes), str(ref)

    def _decrypt(self, app_id: UUID, data: bytes, ref: str) -> bytes:
        key = base64.b64decode(self._store.get(SecretRef.parse(ref)).get_secret_value())
        return AESGCM(key).decrypt(data[:12], data[12:], app_id.bytes)  # the app's ID is bound to its secret

    # Checking a code -------------------------------------------------------------------------------------------

    def check_code(self, tx: Transaction, user_id: UUID, given: str) -> str | None:
        """Inside a writable transaction: which kind of code was right, "app" or "recovery_code", or None.

        A right code is used up in the same transaction, so a second request with it waits and then fails.
        """
        apps = tx.rows(
            "select id, encrypted_data, vault_key_ref, last_code_step from identity.second_factors"
            " where user_id = %s and kind = 'authenticator' and confirmed_at is not null order by id for update",
            [user_id],
        )
        for app in apps:
            secret = self._decrypt(app["id"], bytes(app["encrypted_data"]), app["vault_key_ref"])
            step = matching_step(secret, given, app["last_code_step"])
            if step is not None:
                tx.execute(
                    "update identity.second_factors set last_code_step = %s, last_used_at = now() where id = %s",
                    [step, app["id"]],
                )
                return "app"
        if apps and tx.execute(
            "update identity.recovery_codes set used_at = now()"
            " where user_id = %s and code_hash = %s and used_at is null",
            [user_id, _recovery_fingerprint(user_id, given)],
        ):
            return "recovery_code"
        return None

    def confirm(self, user_id: UUID, session_id: UUID, given: str, ip: str) -> bool:
        """'Confirm it is you': a right code marks this session as checked just now."""
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.confirm", actor, writable=True) as tx:
            if not has_second_step(tx, user_id):
                raise ApiError(409, "no_second_step", "Your account has no second step to confirm with.")
            kind = self.check_code(tx, user_id, given)
            if kind is None:
                tx.audit("me.confirm", "session", session_id, succeeded=False, reason="Wrong code")
                return False
            tx.execute("update identity.sessions set second_factor_at = now() where id = %s", [session_id])
            tx.audit("me.confirm", "session", session_id, after={"with": kind})
            return True

    # The person's own apps -------------------------------------------------------------------------------------

    def add(self, user_id: UUID, session_id: UUID, label: str, ip: str) -> NewApp:
        """A new app, waiting for its first code. Replaces any other app of this person that is still waiting."""
        actor = Actor("user", user_id, ip or None, session_id)
        secret = new_secret()
        app_id = UUID(bytes=secrets.token_bytes(16), version=4)
        encrypted, ref = self._encrypt(app_id, secret)
        with self._db.region_wide("me.second_steps", actor, writable=True) as tx:
            person = tx.row(
                "select coalesce(p.login_email, u.contact_email) as account from identity.users u"
                " left join identity.password_logins p on p.user_id = u.id where u.id = %s for update of u",
                [user_id],
            )
            assert person is not None
            tx.execute("delete from identity.second_factors where user_id = %s and confirmed_at is null", [user_id])
            tx.execute(
                "insert into identity.second_factors (id, user_id, kind, label, encrypted_data, vault_key_ref)"
                " values (%s, %s, 'authenticator', %s, %s, %s)",
                [app_id, user_id, label, encrypted, ref],
            )
            codes: list[str] = []
            if not has_second_step(tx, user_id):  # the first app: new recovery codes, replacing any unused ones
                codes = new_recovery_codes()
                tx.execute("delete from identity.recovery_codes where user_id = %s", [user_id])
                for c in codes:
                    tx.execute(
                        "insert into identity.recovery_codes (user_id, code_hash) values (%s, %s)",
                        [user_id, _recovery_fingerprint(user_id, c)],
                    )
            tx.audit(
                "me.add_second_step",
                "second_factor",
                app_id,
                after={"kind": "authenticator", "label": label, "new_recovery_codes": len(codes)},
            )
        return NewApp(app_id, setup_address(secret, str(person["account"]), self._issuer), codes)

    def confirm_new(self, user_id: UUID, session_id: UUID, app_id: UUID, given: str, ip: str) -> bool:
        """Switches on a new app with its first code. That also counts as 'confirm it is you' for this session."""
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.second_steps", actor, writable=True) as tx:
            app = tx.row(
                "select encrypted_data, vault_key_ref from identity.second_factors"
                " where id = %s and user_id = %s and confirmed_at is null for update",
                [app_id, user_id],
            )
            if app is None:
                raise NO_SUCH_APP  # another person's app, one already on, or none at all
            step = matching_step(self._decrypt(app_id, bytes(app["encrypted_data"]), app["vault_key_ref"]), given, None)
            if step is None:
                tx.audit("me.confirm_second_step", "second_factor", app_id, succeeded=False, reason="Wrong code")
                return False
            tx.execute(
                "update identity.second_factors set confirmed_at = now(), last_used_at = now(), last_code_step = %s"
                " where id = %s",
                [step, app_id],
            )
            tx.execute("update identity.sessions set second_factor_at = now() where id = %s", [session_id])
            tx.audit("me.confirm_second_step", "second_factor", app_id, after={"confirmed": True})
            return True

    def list_mine(self, user_id: UUID, limit: int, cursor: str | None) -> Page[dict[str, Any]]:
        last = decode_cursor(cursor, 1)
        with self._db.region_wide("me.second_steps", Actor("user", user_id)) as tx:
            rows = tx.rows(
                "select id, user_id, kind, label, confirmed_at, last_used_at from identity.second_factors"
                " where user_id = %s and (%s::uuid is null or id > %s::uuid) order by id limit %s",
                [user_id, last[0] if last else None, last[0] if last else None, limit + 1],
            )
        return page(rows, limit, lambda r: [str(r["id"])])

    def remove(self, user_id: UUID, session_id: UUID, app_id: UUID, ip: str) -> None:
        actor = Actor("user", user_id, ip or None, session_id)
        with self._db.region_wide("me.second_steps", actor, writable=True) as tx:
            tx.execute("select 1 from identity.users where id = %s for update", [user_id])  # one removal at a time
            app = tx.row(
                "select confirmed_at is not null as working from identity.second_factors"
                " where id = %s and user_id = %s",
                [app_id, user_id],
            )
            if app is None:
                raise NO_SUCH_APP
            others = tx.row(
                "select count(*) as n from identity.second_factors"
                " where user_id = %s and confirmed_at is not null and id <> %s",
                [user_id, app_id],
            )
            last = app["working"] and others is not None and others["n"] == 0
            if last and needs_second_step(tx, user_id):
                raise LAST_ONE_NEEDED
            if last:
                short = tx.row("select short_password from identity.password_logins where user_id = %s", [user_id])
                if short is not None and short["short_password"]:
                    raise PASSWORD_TOO_SHORT
            tx.execute("delete from identity.second_factors where id = %s", [app_id])
            if last:
                tx.execute("delete from identity.recovery_codes where user_id = %s", [user_id])
            tx.audit("me.remove_second_step", "second_factor", app_id, after={"was_last": last})
