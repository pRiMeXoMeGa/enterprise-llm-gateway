"""Step 1.07: authenticator apps, recovery codes, signing in with a second step and "confirm it is you"."""

import logging
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from conftest import (
    GOOD,
    NEW,
    ROOT,
    Client,
    Services,
    address,
    api_routes,
    app_code,
    app_secret,
    at_once,
    confirmed,
    owner_row,
    sign_in,
    with_app,
)
from llm_control.access import SignInCheck

APPS = "/api/v1/me/second-factors"
FINISH = "/api/v1/auth/second-factor"


def signed_in(client: object, services: Services) -> str:
    email = address()
    confirmed(client, services, email)  # type: ignore[arg-type]
    assert sign_in(client, email).json() == {"status": "signed_in"}  # type: ignore[arg-type]
    return email


def run(services: Services, database: tuple[str, Path], query: str, params: list[object]) -> None:
    with services.connect(database[0]) as c:
        c.execute(query.encode(), params)


def make_platform_owner(services: Services, database: tuple[str, Path], email: str) -> None:
    run(
        services,
        database,
        "insert into identity.platform_owners (user_id)"
        " select user_id from identity.password_logins where login_email = %s",
        [email],
    )


def make_admin(services: Services, database: tuple[str, Path], email: str, role: str) -> None:
    """A member of a made-up organization that does not ask everyone for a second step, holding one role."""
    org = uuid.uuid4()
    person = "(select user_id from identity.password_logins where login_email = %s)"
    run(
        services,
        database,
        "insert into tenancy.organizations (id, name, slug, require_second_factor) values (%s, 'Northwind', %s, false)",
        [org, f"northwind-{org.hex[:8]}"],
    )
    run(
        services,
        database,
        f"insert into tenancy.organization_members (organization_id, user_id) values (%s, {person})",
        [org, email],
    )
    run(
        services,
        database,
        f"insert into tenancy.role_assignments (organization_id, user_id, role_code) values (%s, {person}, %s)",
        [org, email, role],
    )


# Adding an app ------------------------------------------------------------------------------------------------------


def test_an_app_works_only_after_its_first_code(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post(APPS, json={"kind": "authenticator", "label": "Phone"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["setup_address"].startswith("otpauth://totp/LLM%20Gateway%20%28uae%29%3A")
    assert len(body["recovery_codes"]) == 10
    listed = client.get(APPS).json()["items"]
    assert [(a["id"], a["label"], a["confirmed_at"]) for a in listed] == [(body["id"], "Phone", None)]

    secret = app_secret(body["setup_address"])
    wrong = client.post(
        f"{APPS}/{body['id']}/confirm", json={"code": "000000" if app_code(secret) != "000000" else "111111"}
    )
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "code_wrong"
    assert client.post(f"{APPS}/{body['id']}/confirm", json={"code": app_code(secret)}).status_code == 204
    assert client.get(APPS).json()["items"][0]["confirmed_at"] is not None


def test_a_second_app_comes_without_new_recovery_codes(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    with_app(client)
    r = client.post(APPS, json={"kind": "authenticator", "label": "Tablet"})
    assert r.status_code == 201 and r.json()["recovery_codes"] == []


def test_passkeys_come_later(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post(APPS, json={"kind": "passkey", "label": "Laptop"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "kind_not_available"


# Signing in -----------------------------------------------------------------------------------------------------------


def test_with_an_app_a_sign_in_needs_a_code(control: Client, services: Services) -> None:
    laptop, phone = control(), control()
    email = signed_in(laptop, services)
    secret, _ = with_app(laptop)
    r = sign_in(phone, email)
    assert r.json() == {"status": "second_factor_needed"}
    assert "__Host-session" not in r.cookies and "__Host-second-step" in r.cookies
    assert phone.get("/api/v1/me").status_code == 401, "no session before the code"
    done = phone.post(FINISH, json={"code": app_code(secret, 1)})
    assert done.status_code == 204, done.text
    assert "__Host-session" in done.cookies
    assert phone.get("/api/v1/me").status_code == 200
    assert phone.post(FINISH, json={"code": app_code(secret, 1)}).status_code == 401, "the waiting sign-in is used up"


def test_the_same_code_is_refused_the_second_time(control: Client, services: Services) -> None:
    laptop, phone, tablet = control(), control(), control()
    email = signed_in(laptop, services)
    secret, _ = with_app(laptop)
    used = app_code(secret, 1)
    sign_in(phone, email)
    assert phone.post(FINISH, json={"code": used}).status_code == 204
    sign_in(tablet, email)
    again = tablet.post(FINISH, json={"code": used})
    assert again.status_code == 400 and again.json()["error"]["code"] == "code_wrong"
    assert tablet.post(FINISH, json={"code": app_code(secret)}).status_code == 400, "an older code is used up too"


def test_one_code_sent_twice_at_the_same_moment_works_once(control: Client, services: Services) -> None:
    laptop = control()
    email = signed_in(laptop, services)
    secret, _ = with_app(laptop)
    devices = [control(), control()]
    for d in devices:
        assert sign_in(d, email).json() == {"status": "second_factor_needed"}
    used = app_code(secret, 1)
    tries = iter(devices)
    codes = sorted(r.status_code for r in at_once(2, lambda: next(tries).post(FINISH, json={"code": used})))
    assert codes == [204, 400]


def test_a_recovery_code_works_once_however_it_is_typed(control: Client, services: Services) -> None:
    laptop, phone, tablet = control(), control(), control()
    email = signed_in(laptop, services)
    _, codes = with_app(laptop)
    sign_in(phone, email)
    assert phone.post(FINISH, json={"code": f" {codes[0].upper().replace('-', ' ')} "}).status_code == 204
    sign_in(tablet, email)
    assert tablet.post(FINISH, json={"code": codes[0]}).status_code == 400
    assert tablet.post(FINISH, json={"code": codes[1]}).status_code == 204


def test_finishing_needs_the_cookie_of_a_waiting_sign_in(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post(FINISH, json={"code": "123456"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "second_step_expired"
    client.cookies.set("__Host-second-step", "made-up", domain="testserver.local")
    assert client.post(FINISH, json={"code": "123456"}).status_code == 401


def test_wrong_codes_are_locked_out_like_passwords(control: Client, services: Services) -> None:
    laptop, phone = control(), control(SIGN_IN_LOCK_AFTER="2")
    email = signed_in(laptop, services)
    with_app(laptop)
    sign_in(phone, email)
    codes = [phone.post(FINISH, json={"code": "000000"}).status_code for _ in range(3)]
    assert codes == [400, 400, 429]


def test_a_wrong_code_is_in_the_audit_log_without_the_code(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    laptop, phone = control(), control()
    email = signed_in(laptop, services)
    with_app(laptop)
    sign_in(phone, email)
    phone.post(FINISH, json={"code": "000000"})
    found = owner_row(
        services,
        database,
        "select count(*), bool_and(a.after_value is null) from ops.audit_events a"
        " join identity.password_logins p on p.user_id = a.actor_id"
        " where a.action = 'account.second_step' and not a.succeeded and p.login_email = %s",
        [email],
    )
    assert found == (1, True)


# Confirm it is you --------------------------------------------------------------------------------------------------


def test_a_sensitive_action_asks_again_after_10_minutes(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    _, codes = with_app(client)
    change = {"current_password": GOOD, "new_password": "eight-ch"}
    run(
        services,
        database,
        "update identity.sessions set second_factor_at = now() - interval '11 minutes'"
        " where user_id = (select user_id from identity.password_logins where login_email = %s)",
        [email],
    )
    r = client.post("/api/v1/me/password", json=change)
    assert r.status_code == 403 and r.json()["error"]["code"] == "confirm_it_is_you"
    assert client.post("/api/v1/me/confirm", json={"code": codes[0]}).status_code == 204
    assert client.post("/api/v1/me/password", json=change).status_code == 204, "8 characters with a second step"


def test_without_a_second_step_a_password_needs_15_characters(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post("/api/v1/me/password", json={"current_password": GOOD, "new_password": "eight-ch"})
    assert r.status_code == 422 and "15" in r.json()["error"]["message"]


def test_confirming_without_a_second_step_is_refused(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post("/api/v1/me/confirm", json={"code": "123456"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_second_step"


def test_every_built_operation_marked_in_the_api_file_asks_again(control: Client) -> None:
    api = yaml.safe_load((ROOT / "api" / "control.openapi.yaml").read_text(encoding="utf-8"))
    marked = {
        op["operationId"]
        for ops in api["paths"].values()
        for op in ops.values()
        if isinstance(op, dict) and op.get("x-second-factor")
    }
    built = {}
    for route in api_routes(control().app):
        checks = [d.call for d in route.dependant.dependencies if isinstance(d.call, SignInCheck)]
        if checks:
            built[route.name] = checks[0].confirm
    asking = {name for name, confirm in built.items() if confirm}
    assert asking == marked & set(built), "only the operations marked x-second-factor, and every one of them"
    assert {"changePassword", "addSecondFactor", "removeSecondFactor", "createEmergencyAccount"} <= asking


# Removing an app ----------------------------------------------------------------------------------------------------


def test_an_app_can_be_removed_and_the_recovery_codes_go_with_the_last(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    with_app(client)
    app = client.get(APPS).json()["items"][0]["id"]
    assert client.delete(f"{APPS}/{app}").status_code == 204
    assert client.get(APPS).json()["items"] == []
    left = owner_row(
        services,
        database,
        "select count(*) from identity.recovery_codes c join identity.password_logins p on p.user_id = c.user_id"
        " where p.login_email = %s",
        [email],
    )
    assert left == (0,)
    assert sign_in(control(), email).json() == {"status": "signed_in"}


@pytest.mark.parametrize("who", ["platform_owner", "organization_admin", "security_admin", "finance_admin"])
def test_an_administrator_cannot_remove_the_last_second_step(
    control: Client, services: Services, database: tuple[str, Path], who: str
) -> None:
    client = control()
    email = signed_in(client, services)
    with_app(client)
    if who == "platform_owner":
        make_platform_owner(services, database, email)
    else:
        make_admin(services, database, email, who)
    app = client.get(APPS).json()["items"][0]["id"]
    r = client.delete(f"{APPS}/{app}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "second_step_required"
    with_app(client)  # with a second app, the first one can go
    assert client.delete(f"{APPS}/{app}").status_code == 204


def test_the_last_app_stays_while_the_password_is_short(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    with_app(client)
    assert (
        client.post("/api/v1/me/password", json={"current_password": GOOD, "new_password": "eight-ch"}).status_code
        == 204
    )
    app = client.get(APPS).json()["items"][0]["id"]
    r = client.delete(f"{APPS}/{app}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "password_too_short"
    change = {"current_password": "eight-ch", "new_password": GOOD}
    assert client.post("/api/v1/me/password", json=change).status_code == 204
    assert client.delete(f"{APPS}/{app}").status_code == 204


# Who must have one ----------------------------------------------------------------------------------------------------


def test_someone_who_needs_a_second_step_can_only_set_it_up(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    make_platform_owner(services, database, email)
    r = client.patch("/api/v1/me", json={"display_name": "Sara"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "second_step_setup_needed"
    assert client.get("/api/v1/me").status_code == 200
    assert client.get("/api/v1/me/sessions").status_code == 200
    with_app(client)
    assert client.patch("/api/v1/me", json={"display_name": "Sara"}).status_code == 200


# Two people -----------------------------------------------------------------------------------------------------------


def test_one_person_cannot_see_switch_on_or_remove_anothers_app(control: Client, services: Services) -> None:
    sara, omar = control(), control()
    signed_in(sara, services)
    signed_in(omar, services)
    with_app(omar)
    waiting = omar.post(APPS, json={"kind": "authenticator", "label": "Tablet"}).json()
    working = next(a["id"] for a in omar.get(APPS).json()["items"] if a["confirmed_at"])
    assert sara.get(APPS).json()["items"] == []
    secret = app_secret(waiting["setup_address"])
    assert sara.post(f"{APPS}/{waiting['id']}/confirm", json={"code": app_code(secret)}).status_code == 404
    assert sara.delete(f"{APPS}/{working}").status_code == 404
    assert sara.delete(f"{APPS}/{uuid.uuid4()}").status_code == 404
    assert len(omar.get(APPS).json()["items"]) == 2


# Secrets --------------------------------------------------------------------------------------------------------------


def test_no_app_secret_or_recovery_code_is_stored_or_logged(
    control: Client, services: Services, database: tuple[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client = control()
    email = signed_in(client, services)
    secret, codes = with_app(client)
    stored = owner_row(
        services,
        database,
        "select f.encrypted_data, f.vault_key_ref, (select string_agg(encode(c.code_hash, 'hex'), '')"
        " from identity.recovery_codes c where c.user_id = f.user_id)"
        " from identity.second_factors f join identity.password_logins p on p.user_id = f.user_id"
        " where p.login_email = %s",
        [email],
    )
    assert secret not in bytes(stored[0])
    assert stored[1].startswith("second-step-key/")
    texts = [caplog.text, str(stored[2])]
    for c in codes:
        assert all(c not in t and c.replace("-", "") not in t for t in texts)


# Found by the review of 1.07 -----------------------------------------------------------------------------------------


def test_a_password_reset_ends_sign_ins_waiting_for_their_code(control: Client, services: Services) -> None:
    from conftest import mails, token

    laptop, thief = control(), control()
    email = signed_in(laptop, services)
    secret, _ = with_app(laptop)
    assert sign_in(thief, email).json() == {"status": "second_factor_needed"}
    assert laptop.post("/api/v1/auth/password/forgot", json={"email": email}).status_code == 202
    link = token(mails(services, email)[-1])
    assert laptop.post("/api/v1/auth/password/reset", json={"token": link, "password": NEW}).status_code == 204
    r = thief.post(FINISH, json={"code": app_code(secret, 1)})
    assert r.status_code == 401 and r.json()["error"]["code"] == "second_step_expired"


def test_one_waiting_sign_in_opens_one_session_even_with_two_right_codes(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    laptop, phone = control(), control()
    email = signed_in(laptop, services)
    _, codes = with_app(laptop)
    sign_in(phone, email)
    tries = iter(codes[:2])
    results = sorted(r.status_code for r in at_once(2, lambda: phone.post(FINISH, json={"code": next(tries)})))
    assert results == [204, 401]
    sessions = owner_row(
        services,
        database,
        "select count(*) from identity.sessions s join identity.password_logins p on p.user_id = s.user_id"
        " where p.login_email = %s and s.ended_at is null",
        [email],
    )
    assert sessions == (2,), "the laptop's and one new one"


def test_a_short_password_and_removing_the_last_app_at_once_never_leave_both(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    def race(client: Any, app: str) -> None:
        change = {"current_password": GOOD, "new_password": "eight-ch"}
        calls: list[Callable[[], Any]] = [
            lambda: client.post("/api/v1/me/password", json=change),
            lambda: client.delete(f"{APPS}/{app}"),
        ]
        order = iter(calls)
        at_once(2, lambda: next(order)())

    for _ in range(6):
        client = control()
        email = signed_in(client, services)
        with_app(client)
        race(client, client.get(APPS).json()["items"][0]["id"])
        short, apps = owner_row(
            services,
            database,
            "select p.short_password, (select count(*) from identity.second_factors f where f.user_id = p.user_id"
            " and f.confirmed_at is not null) from identity.password_logins p where p.login_email = %s",
            [email],
        )
        assert not (short and apps == 0), "a short password always keeps its second step"


def test_one_person_cannot_use_anothers_codes(control: Client, services: Services) -> None:
    sara, sara_phone, omar = control(), control(), control()
    sara_email = signed_in(sara, services)
    with_app(sara)
    signed_in(omar, services)
    omar_secret, omar_codes = with_app(omar)
    sign_in(sara_phone, sara_email)
    for code in (app_code(omar_secret, 1), omar_codes[0]):
        assert sara_phone.post(FINISH, json={"code": code}).status_code == 400
        assert sara.post("/api/v1/me/confirm", json={"code": code}).status_code == 400
