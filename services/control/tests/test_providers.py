"""Step 1.14: provider subscriptions, accounts and secrets.

The provider is a small stand-in for OpenAI on this computer, so no outside service is called. It is reached as a
server of our own on the private network, which is the only kind of address a test can reach without the internet.
"""

import asyncio
import logging
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from conftest import Client, OpenAIStandIn, Services, new_org, owner_row, signed_in_member, user_id_of, vault
from llm_control.providers import Providers
from llm_shared.secret_store import SecretDisabled, SecretRef

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"


def made_up_secret() -> str:
    """A different made-up key each time, long enough that its last four characters are shown."""
    return "made-up-key-" + secrets.token_hex(12)


class Org:
    def __init__(self, control: Client, services: Services, database: tuple[str, Path]) -> None:
        self.id = new_org(services, database)
        self.admin, email = signed_in_member(control, services, database, self.id, "organization_admin")
        self.admin_id = user_id_of(services, database, email)
        self.path = ORG.format(self.id)
        self.services, self.database = services, database
        self.refs: dict[str, SecretRef] = {}

    def provider(self, code: str) -> str:
        found = self.admin.get(self.path + "/providers", params={"limit": 100}).json()["items"]
        return str(next(p["id"] for p in found if p["code"] == code))

    def subscription(self, code: str = "own-server", name: str = "Our servers") -> dict[str, Any]:
        r = self.admin.post(self.path + "/subscriptions", json={"provider_id": self.provider(code), "name": name})
        assert r.status_code == 201, r.text
        return dict(r.json())

    def account(self, host: str, secret: str | None, **fields: Any) -> Any:
        body = {
            "subscription_id": self.subscription(name="s-" + uuid.uuid4().hex[:6])["id"],
            "name": "Main",
            "connection_type": "openai_compatible",
            "is_self_hosted": True,
            "endpoint_host": host,
            "base_path": "/v1",
            "owner_id": self.admin_id,
            **({"secret": secret} if secret is not None else {}),
            **fields,
        }
        return self.admin.post(self.path + "/accounts", json=body)

    def credentials(self, account: str) -> list[dict[str, Any]]:
        return list(self.admin.get(self.path + f"/accounts/{account}/credentials").json()["items"])

    def vault_ref_of(self, credential: dict[str, Any]) -> SecretRef:
        """For a secret whose row is gone: its address in the vault, as the audit log cannot give it."""
        return self.refs[str(credential["id"])]

    def vault_ref(self, credential: str) -> SecretRef:
        (ref,) = owner_row(
            self.services,
            self.database,
            "select vault_ref from gateway.credential_versions where id = %s",
            [credential],
        )
        found = SecretRef.parse(ref)
        self.refs[credential] = found
        return found


@pytest.fixture
def org(control: Client, services: Services, database: tuple[str, Path]) -> Org:
    return Org(control, services, database)


# Adding an account ------------------------------------------------------------------------------------------------


def test_the_providers_an_account_can_be_for(org: Org) -> None:
    codes = {p["code"] for p in org.admin.get(org.path + "/providers", params={"limit": 100}).json()["items"]}
    assert {"test-model", "openai", "anthropic", "azure-foundry", "amazon-bedrock", "own-server"} <= codes


def test_a_working_account_is_saved_switched_on_and_its_secret_never_comes_back(
    org: Org,
    openai: OpenAIStandIn,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    caplog.set_level(logging.DEBUG)
    made = org.account(openai.host, key)
    assert made.status_code == 201, made.text
    account = made.json()
    assert (account["status"], account["allowed_here"]) == ("active", True)
    secret = account["current_secret"]
    assert (secret["last_four"], secret["last_test_ok"]) == (key[-4:], True)
    assert date.fromisoformat(secret["rotate_by"]) == datetime.now(UTC).date() + timedelta(days=90)

    # The secret is in the vault, encrypted, and the database holds only where it is.
    (credential,) = org.credentials(account["id"])
    assert vault(tmp_path).get(org.vault_ref(credential["id"])).get_secret_value() == key
    assert "vault_ref" not in credential

    # Then it is looked for everywhere: replies, the vault file, the database, the audit log and the logs.
    tested = org.admin.post(org.path + f"/accounts/{account['id']}/test")
    assert tested.json() == {"is_working": True, "message": "The provider answered."}
    replies = [
        made.text,
        tested.text,
        org.admin.get(org.path + "/accounts").text,
        org.admin.get(org.path + f"/accounts/{account['id']}").text,
        org.admin.get(org.path + f"/accounts/{account['id']}/credentials").text,
        org.admin.get(org.path + "/audit-events", headers={"Accept": "text/csv"}).text,
        org.admin.get(org.path + "/audit-events").text,
    ]
    (rows,) = owner_row(
        org.services,
        org.database,
        "select json_agg(t)::text from (select * from gateway.provider_accounts a"
        " join gateway.credential_versions c on c.account_id = a.id where a.organization_id = %s) t",
        [org.id],
    )
    (audit,) = owner_row(
        org.services,
        org.database,
        "select json_agg(e)::text from ops.audit_events e where organization_id = %s",
        [org.id],
    )
    places = [*replies, (tmp_path / "secrets.json").read_text(encoding="utf-8"), rows, audit, caplog.text]
    assert all(key not in place for place in places)
    assert all(key[:-4] not in place for place in places)  # not even most of it


def test_a_secret_the_provider_refuses_is_saved_but_switched_off(org: Org, openai: OpenAIStandIn) -> None:
    made = org.account(openai.host, made_up_secret())
    assert made.status_code == 201, made.text
    account = made.json()
    assert (account["status"], account["current_secret"]["last_test_ok"]) == ("disabled", False)
    r = org.admin.post(org.path + f"/accounts/{account['id']}/test")
    assert r.json() == {"is_working": False, "message": "The provider refused the secret."}


def test_an_address_the_region_does_not_list_is_saved_but_switched_off_and_stays_off(
    org: Org, openai: OpenAIStandIn
) -> None:
    calls = openai.calls
    made = org.account(
        "api.openai.com", made_up_secret(), connection_type="openai", is_self_hosted=False, base_path="/v1"
    )
    assert made.status_code == 201, made.text
    account = made.json()
    assert (account["status"], account["allowed_here"]) == ("disabled", False)
    on = org.admin.patch(
        org.path + f"/accounts/{account['id']}", json={"status": "active"}, headers={"If-Match": made.headers["etag"]}
    )
    assert (on.status_code, on.json()["error"]["code"]) == (409, "not_allowed_here")
    assert openai.calls == calls


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"endpoint_host": "10.0.0.5", "is_self_hosted": False, "connection_type": "openai"}, "validation_failed"),
        ({"endpoint_host": "localhost:11434", "is_self_hosted": False}, "validation_failed"),
        ({"endpoint_host": "169.254.169.254"}, "validation_failed"),  # even for our own servers
        ({"endpoint_host": "metadata.google.internal"}, "validation_failed"),
        ({"endpoint_host": "ollama/v1"}, "validation_failed"),
        (
            {
                "connection_type": "bedrock",
                "endpoint_host": "bedrock-runtime.us-east-1.amazonaws.com",
                "is_self_hosted": False,
            },
            "not_ready_yet",  # in part 2 of step 1.21
        ),
        (
            {"sign_in_method": "private_network", "is_self_hosted": False, "endpoint_host": "ollama"},
            "validation_failed",
        ),
    ],
)
def test_addresses_that_are_refused(org: Org, fields: dict[str, Any], code: str) -> None:
    r = org.account("x", None if fields.get("sign_in_method") == "private_network" else made_up_secret(), **fields)
    assert (r.status_code, r.json()["error"]["code"]) == (422, code), r.text


def test_our_own_server_on_the_private_network_needs_no_key_and_takes_none(org: Org, openai: OpenAIStandIn) -> None:
    keyless = org.account(openai.host, None, sign_in_method="private_network")
    assert keyless.status_code == 201
    assert keyless.json()["current_secret"] is None
    with_key = org.account(openai.host, made_up_secret(), sign_in_method="private_network")
    assert (with_key.status_code, with_key.json()["error"]["param"]) == (422, "secret")
    no_key = org.account(openai.host, None)
    assert (no_key.status_code, no_key.json()["error"]["param"]) == (422, "secret")


def test_a_refused_request_never_repeats_the_secret(org: Org, openai: OpenAIStandIn) -> None:
    too_long = "made-up-" + "z" * 5000
    r = org.account(openai.host, too_long)
    assert r.status_code == 422 and "zzzz" not in r.text


def test_a_new_address_takes_the_secret_away_so_it_is_never_sent_there(
    control: Client, services: Services, database: tuple[str, Path], org: Org, openai: OpenAIStandIn, tmp_path: Path
) -> None:
    """Someone who may change an account must not be able to send its saved secret to a machine of their own."""
    key = made_up_secret()
    openai.keys.add(key)
    made = org.account(openai.host, key)
    path = org.path + f"/accounts/{made.json()['id']}"
    (old,) = org.credentials(made.json()["id"])
    org.vault_ref(old["id"])  # remembered, since the row goes with the move
    both = org.admin.patch(
        path,
        json={"endpoint_host": f"localhost:{openai.port}", "status": "active"},
        headers={"If-Match": made.headers["etag"]},
    )
    assert (both.status_code, both.json()["error"]["code"]) == (409, "test_first")
    moved = org.admin.patch(
        path, json={"endpoint_host": f"localhost:{openai.port}"}, headers={"If-Match": made.headers["etag"]}
    )
    assert (moved.json()["status"], moved.json()["current_secret"]) == ("disabled", None)
    assert org.credentials(made.json()["id"]) == []
    with pytest.raises(SecretDisabled):
        vault(tmp_path).get(org.vault_ref_of(old))
    sent = len(openai.sent)
    tested = org.admin.post(path + "/test")
    assert not tested.json()["is_working"]
    assert key not in openai.sent[sent:]  # the old secret never went to the new address
    other, _ = signed_in_member(control, services, database, org.id, "organization_admin")
    restore = other.post(path + f"/credentials/{old['id']}/restore", json={"reason": "Bring it back"})
    assert restore.status_code == 404  # nor can it be brought back there

    # A secret typed again, for the new address, is tested there and switched on.
    saved = org.admin.post(path + "/credentials", json={"secret": key})
    assert saved.status_code == 201, saved.text
    now = org.admin.get(path)
    on = org.admin.patch(path, json={"status": "active"}, headers={"If-Match": now.headers["etag"]})
    assert on.json()["status"] == "active"


def test_our_own_server_must_be_on_the_region_list_so_no_customer_can_probe_the_network(
    org: Org, openai: OpenAIStandIn
) -> None:
    calls = openai.calls
    for host in ("postgres:5432", "valkey:6379", "gateway:8000", "10.0.0.5:80"):
        made = org.account(host, None, sign_in_method="private_network")
        assert made.status_code == 201, made.text
        assert (made.json()["status"], made.json()["allowed_here"]) == ("disabled", False)
        r = org.admin.post(org.path + f"/accounts/{made.json()['id']}/test")
        assert r.json() == {
            "is_working": False,
            "message": "The region does not list this address, so no call goes there.",
        }
    assert openai.calls == calls


def test_a_key_never_goes_without_encryption(org: Org, openai: OpenAIStandIn) -> None:
    with_key = org.account(openai.host, made_up_secret(), plain_http=True)
    assert (with_key.status_code, with_key.json()["error"]["param"]) == (422, "plain_http")
    not_ours = org.account(
        "ae.api.openai.com", None, plain_http=True, is_self_hosted=False, sign_in_method="private_network"
    )
    assert not_ours.status_code == 422
    keyless = org.account(openai.host, None, plain_http=True, sign_in_method="private_network")
    assert keyless.status_code == 201
    assert keyless.json()["plain_http"] is True


def test_a_secret_with_characters_no_provider_takes_is_refused_without_repeating_it(
    org: Org, openai: OpenAIStandIn
) -> None:
    for secret in ("made-up-kéy-00001234", "made-up key 00001234", "made-up-key\n00001234"):
        r = org.account(openai.host, secret)
        assert r.status_code == 422, secret
        assert "00001234" not in r.text


def test_a_secret_switched_off_in_the_vault_makes_the_test_fail_plainly(
    org: Org, openai: OpenAIStandIn, tmp_path: Path
) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    account = org.account(openai.host, key).json()["id"]
    (credential,) = org.credentials(account)
    vault(tmp_path, writable=True).disable(org.vault_ref(credential["id"]))
    r = org.admin.post(org.path + f"/accounts/{account}/test")
    assert r.status_code == 200
    assert r.json() == {"is_working": False, "message": "The secret is switched off in the vault. Save a new one."}


def test_an_account_whose_address_is_no_longer_listed_is_switched_off_by_its_test(org: Org) -> None:
    sub = org.subscription("openai", "Company")
    account = str(uuid.uuid4())
    with org.services.connect(org.database[0]) as c:  # as if the region's list had changed since it was saved
        c.execute(
            "insert into gateway.provider_accounts (organization_id, id, subscription_id, name, connection_type,"
            " endpoint_host, owner_id) values (%s, %s, %s, 'Old', 'openai', 'api.openai.com', %s)",
            [org.id, account, sub["id"], org.admin_id],
        )
    r = org.admin.post(org.path + f"/accounts/{account}/test")
    assert r.json() == {"is_working": False, "message": "The region does not list this address, so no call goes there."}
    assert org.admin.get(org.path + f"/accounts/{account}").json()["status"] == "disabled"


# Changing a secret in three moves ---------------------------------------------------------------------------------


def test_a_secret_changes_in_three_moves(control: Client, org: Org, openai: OpenAIStandIn, tmp_path: Path) -> None:
    old, new = made_up_secret(), made_up_secret()
    openai.keys.update({old, new})
    account = org.account(openai.host, old).json()["id"]
    path = org.path + f"/accounts/{account}/credentials"
    (first,) = org.credentials(account)

    # 1: a new secret that does not work is refused, and the old one stays.
    refused = org.admin.post(path, json={"secret": made_up_secret()})
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "secret_not_working")
    assert [c["status"] for c in org.credentials(account)] == ["active"]

    # 2: one that works becomes the active one; the old one stays readable for running calls.
    saved = org.admin.post(path, json={"secret": new, "rotate_by": str(date.today() + timedelta(days=30))})
    assert saved.status_code == 201, saved.text
    assert (saved.json()["last_four"], saved.json()["status"]) == (new[-4:], "active")
    statuses = {c["id"]: c["status"] for c in org.credentials(account)}
    assert statuses == {first["id"]: "previous", saved.json()["id"]: "active"}
    store = vault(tmp_path)
    assert store.get(org.vault_ref(first["id"])).get_secret_value() == old

    # 3: ten minutes later the old one is switched off in the vault.
    app = control().app
    assert isinstance(app, FastAPI)
    providers: Providers = app.state.providers
    assert providers.revoke_due(datetime.now(UTC) + timedelta(minutes=9)) == 0
    assert providers.revoke_due(datetime.now(UTC) + timedelta(minutes=11)) == 1
    assert {c["id"]: c["status"] for c in org.credentials(account)}[first["id"]] == "revoked"
    with pytest.raises(SecretDisabled):
        store.get(org.vault_ref(first["id"]))
    (entries,) = owner_row(
        org.services,
        org.database,
        "select count(*) from ops.audit_events where action = 'credential.revoke' and resource_id = %s",
        [first["id"]],
    )
    assert entries == 1


def test_a_secret_changes_while_calls_run_and_no_call_fails(org: Org, openai: OpenAIStandIn, tmp_path: Path) -> None:
    """Each call does what the Gateway does: read the active secret's address, read the secret, call with it."""
    keys = [made_up_secret() for _ in range(4)]
    openai.keys.update(keys)
    account = org.account(openai.host, keys[0]).json()["id"]
    store = vault(tmp_path)
    stop = threading.Event()

    def call() -> list[int]:
        answers = []
        while not stop.is_set():
            (ref,) = owner_row(
                org.services,
                org.database,
                "select vault_ref from gateway.credential_versions where account_id = %s and status = 'active'",
                [account],
            )
            time.sleep(0.01)  # the call is under way when the secret changes
            answers.append(openai.answers(store.get(SecretRef.parse(ref)).get_secret_value()))
        return answers

    with ThreadPoolExecutor(4) as pool:
        running = [pool.submit(call) for _ in range(4)]
        for key in keys[1:]:
            r = org.admin.post(org.path + f"/accounts/{account}/credentials", json={"secret": key})
            assert r.status_code == 201, r.text
        time.sleep(0.2)
        stop.set()
        answers = [a for f in running for a in f.result()]
    assert answers and set(answers) == {200}


def test_returning_to_an_earlier_secret_needs_a_second_person(
    control: Client, services: Services, database: tuple[str, Path], org: Org, openai: OpenAIStandIn
) -> None:
    first, second = made_up_secret(), made_up_secret()
    openai.keys.update({first, second})
    account = org.account(openai.host, first).json()["id"]
    (old,) = org.credentials(account)
    org.admin.post(org.path + f"/accounts/{account}/credentials", json={"secret": second})
    restore = org.path + f"/accounts/{account}/credentials/{old['id']}/restore"

    mine = org.admin.post(restore, json={"reason": "The new key was given to the wrong team"})
    assert (mine.status_code, mine.json()["error"]["code"]) == (403, "second_person_needed")
    other, email = signed_in_member(control, services, database, org.id, "organization_admin")
    assert other.post(restore, json={}).status_code == 422  # a reason is needed
    done = other.post(restore, json={"reason": "The new key was given to the wrong team"})
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["restore_approved_by"]) == (
        "active",
        user_id_of(services, database, email),
    )
    statuses = sorted(c["status"] for c in org.credentials(account))
    assert statuses == ["active", "previous"]


def test_a_restore_while_the_old_secret_is_switched_off_still_ends_with_a_working_secret(
    control: Client,
    services: Services,
    database: tuple[str, Path],
    org: Org,
    openai: OpenAIStandIn,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The clean-up loop switches the old secret off while the restore is testing it."""
    first, second = made_up_secret(), made_up_secret()
    openai.keys.update({first, second})
    account = org.account(openai.host, first).json()["id"]
    (old,) = org.credentials(account)
    org.admin.post(org.path + f"/accounts/{account}/credentials", json={"secret": second})
    other, _ = signed_in_member(control, services, database, org.id, "organization_admin")
    app = other.app
    assert isinstance(app, FastAPI)
    providers: Providers = app.state.providers
    calls = providers._calls
    real = calls.test

    async def test_while_cleaning_up(target: Any, secret: Any) -> Any:
        answer = await real(target, secret)
        await asyncio.to_thread(providers.revoke_due, datetime.now(UTC) + timedelta(minutes=11))
        return answer

    monkeypatch.setattr(calls, "test", test_while_cleaning_up)
    done = other.post(
        org.path + f"/accounts/{account}/credentials/{old['id']}/restore",
        json={"reason": "The newer key was withdrawn"},
    )
    monkeypatch.undo()
    assert done.status_code == 200, done.text
    assert vault(tmp_path).get(org.vault_ref(old["id"])).get_secret_value() == first  # switched on again
    assert org.admin.post(org.path + f"/accounts/{account}/test").json()["is_working"]


def test_one_secret_the_vault_cannot_switch_off_does_not_stop_the_others(
    control: Client,
    services: Services,
    database: tuple[str, Path],
    openai: OpenAIStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orgs = [Org(control, services, database) for _ in range(2)]
    olds = []
    for o in orgs:
        a, b = made_up_secret(), made_up_secret()
        openai.keys.update({a, b})
        account = o.account(openai.host, a).json()["id"]
        (old,) = o.credentials(account)
        o.admin.post(o.path + f"/accounts/{account}/credentials", json={"secret": b})
        olds.append((o, account, old["id"], o.vault_ref(old["id"])))
    app = orgs[0].admin.app
    assert isinstance(app, FastAPI)
    providers: Providers = app.state.providers
    store = providers._store
    real = store.disable
    stuck = olds[0][3]

    def disable(ref: SecretRef) -> None:
        if ref == stuck:
            raise RuntimeError("The vault is busy")
        real(ref)

    monkeypatch.setattr(store, "disable", disable)
    later = datetime.now(UTC) + timedelta(minutes=11)
    assert providers.revoke_due(later) >= 1
    status = {c["id"]: c["status"] for o, acc, _, _ in olds for c in o.credentials(acc)}
    assert (status[olds[0][2]], status[olds[1][2]]) == ("previous", "revoked")  # the first is tried again later


def test_removing_an_account_finishes_even_when_the_vault_does_not_answer(
    org: Org, openai: OpenAIStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    account = org.account(openai.host, key).json()["id"]
    app = org.admin.app
    assert isinstance(app, FastAPI)
    providers: Providers = app.state.providers

    def broken(ref: SecretRef) -> None:
        raise RuntimeError("The vault is busy")

    monkeypatch.setattr(providers._store, "disable", broken)
    assert org.admin.delete(org.path + f"/accounts/{account}").status_code == 204
    assert org.admin.get(org.path + f"/accounts/{account}").status_code == 404


def test_a_reminder_date_is_at_most_90_days_ahead(org: Org, openai: OpenAIStandIn) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    account = org.account(openai.host, key).json()["id"]
    for day in (date.today() + timedelta(days=91), date.today() - timedelta(days=1)):
        r = org.admin.post(org.path + f"/accounts/{account}/credentials", json={"secret": key, "rotate_by": str(day)})
        assert (r.status_code, r.json()["error"]["param"]) == (422, "rotate_by")


def test_removing_an_account_switches_its_secrets_off(org: Org, openai: OpenAIStandIn, tmp_path: Path) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    account = org.account(openai.host, key).json()["id"]
    (credential,) = org.credentials(account)
    ref = org.vault_ref(credential["id"])
    assert org.admin.delete(org.path + f"/accounts/{account}").status_code == 204
    with pytest.raises(SecretDisabled):
        vault(tmp_path).get(ref)


def test_a_subscription_with_accounts_stays(org: Org, openai: OpenAIStandIn) -> None:
    made = org.account(openai.host, None, sign_in_method="private_network").json()
    r = org.admin.delete(org.path + f"/subscriptions/{made['subscription_id']}")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "in_use")


def test_a_subscription_changes_with_its_etag(org: Org) -> None:
    sub = org.subscription("openai", "Company")
    path = org.path + f"/subscriptions/{sub['id']}"
    assert org.admin.patch(path, json={"name": "x"}).status_code == 428
    changed = org.admin.patch(path, json={"renews_on": "2027-03-01"}, headers={"If-Match": sub["etag"]})
    assert changed.json()["renews_on"] == "2027-03-01"
    stale = org.admin.patch(path, json={"name": "y"}, headers={"If-Match": sub["etag"]})
    assert stale.status_code == 412


# Who may do what --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "reads"),
    [
        ("security_admin", True),
        ("auditor", True),
        ("finance_admin", False),
        ("analyst", False),
    ],
)
def test_each_role_sees_and_changes_only_what_it_may(
    control: Client,
    services: Services,
    database: tuple[str, Path],
    org: Org,
    openai: OpenAIStandIn,
    role: str,
    reads: bool,
) -> None:
    key = made_up_secret()
    openai.keys.add(key)
    made = org.account(openai.host, key).json()
    person, _ = signed_in_member(control, services, database, org.id, role)
    a = org.path + f"/accounts/{made['id']}"
    for path in (org.path + "/accounts", a, a + "/credentials", org.path + "/subscriptions", org.path + "/providers"):
        assert person.get(path).status_code == (200 if reads else 403), (role, path)
    tries = [
        person.post(a + "/credentials", json={"secret": key}),
        person.post(a + "/test"),
        person.delete(a),
        person.post(org.path + "/subscriptions", json={"provider_id": org.provider("openai"), "name": "x"}),
    ]
    assert [r.status_code for r in tries] == [403] * 4, role
