"""Accounts with email and password, used the way a person does: sign up, read the mail, confirm, sign in.

Each test gets its own made-up addresses and its own IP address, so the limits of one test never touch another.
"""

import json
import re
import secrets
import statistics
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from conftest import Services, control_env, login_env, migrated, write_secret
from llm_control.app import create_app
from llm_control.settings import ControlSettings
from llm_shared.settings import load

pytestmark = pytest.mark.services
GOOD = "quiet-mountain-lakes-at-dawn"
NEW = "seven-green-kites-over-the-bay"

type Client = Callable[..., TestClient]


@pytest.fixture(scope="module")
def database(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name, migrated(services, name, tmp_path_factory.mktemp("logins"))
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def control(services: Services, database: tuple[str, Path], tmp_path: Path) -> Iterator[Client]:
    """Starts Control with the given settings. Answers come at once unless a test asks for the delay."""
    name, logins = database
    opened: list[TestClient] = []

    def start(**settings: str) -> TestClient:
        env = control_env(
            tmp_path / f"control-{len(opened)}",
            **login_env(services, name),
            DATABASE_PASSWORD_FILE=str(logins / "app_control"),
            PLATFORM_DATABASE_PASSWORD_FILE=str(logins / "app_platform"),
            SIGN_IN_DATABASE_PASSWORD_FILE=str(logins / "app_sign_in"),
            VALKEY_HOST=services.valkey_host,
            VALKEY_PORT=str(services.valkey_port),
            VALKEY_PASSWORD_FILE=write_secret(tmp_path, "valkey", services.valkey_password),
            LOCAL_MAILBOX_HOST=services.mailpit_host,
            LOCAL_MAILBOX_PORT=str(services.mailpit_smtp_port),
            **{"TRUST_PROXY": "true", "PUBLIC_ANSWER_SECONDS": "0", **settings},
        )
        client = TestClient(create_app(load(ControlSettings, env)), base_url="https://testserver")
        # A made-up address of its own, from the range kept for examples, so no two clients ever share one.
        client.headers["x-real-ip"] = f"2001:db8::{secrets.token_hex(2)}:{secrets.token_hex(2)}:{secrets.token_hex(2)}"
        opened.append(client.__enter__())
        return client

    yield start
    for client in opened:
        client.__exit__(None, None, None)


def address() -> str:
    return f"made-up-{uuid.uuid4().hex[:12]}@northwind.example"


def mails(services: Services, to: str, wait: float = 5.0) -> list[str]:
    """The texts of every mail sent to one address, oldest first."""
    base = f"http://{services.mailpit_host}:{services.mailpit_http_port}/api/v1"  # the local test mailbox
    deadline = time.monotonic() + wait
    while True:
        query = urllib.parse.quote(f'to:"{to}"')
        with urllib.request.urlopen(f"{base}/search?query={query}", timeout=5) as r:  # noqa: S310  (http only)
            found = json.load(r)["messages"]
        if found or time.monotonic() > deadline:
            break
        time.sleep(0.1)
    texts = []
    for m in reversed(found):
        with urllib.request.urlopen(f"{base}/message/{m['ID']}", timeout=5) as r:  # noqa: S310  (http only)
            texts.append(json.load(r)["Text"])
    return texts


def token(text: str) -> str:
    found = re.search(r"#token=([A-Za-z0-9_-]+)", text)
    assert found is not None, text
    return found.group(1)


def sign_up(client: TestClient, email: str, password: str = GOOD) -> None:
    r = client.post("/api/v1/auth/sign-up", json={"email": email, "password": password, "display_name": "Made-up"})
    assert r.status_code == 202, r.text


def confirmed(client: TestClient, services: Services, email: str, password: str = GOOD) -> None:
    sign_up(client, email, password)
    r = client.post("/api/v1/auth/verify-email", json={"token": token(mails(services, email)[-1])})
    assert r.status_code == 204, r.text


def sign_in(client: TestClient, email: str, password: str = GOOD) -> Any:
    return client.post("/api/v1/auth/sign-in", json={"email": email, "password": password})


def owner_row(services: Services, database: tuple[str, Path], query: str, params: list[Any]) -> tuple[Any, ...]:
    with services.connect(database[0]) as c:
        found = c.execute(query.encode(), params).fetchone()
    assert found is not None
    return tuple(found)


# Done when: a person can sign up, confirm the address in the local mailbox and sign in -------------------------


def test_a_person_signs_up_confirms_the_address_in_the_mailbox_and_signs_in(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client, email = control(), address()
    sign_up(client, email)
    (text,) = mails(services, email)
    assert "https://uae.example.com/verify-email#token=" in text and "24 hours" in text
    assert sign_in(client, email).json()["error"]["code"] == "email_not_confirmed"

    assert client.post("/api/v1/auth/verify-email", json={"token": token(text)}).status_code == 204
    r = sign_in(client, email)
    assert r.status_code == 200 and r.json() == {"status": "signed_in"}
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    assert all(part in cookie for part in ("Max-Age=600", "Path=/", "Secure", "HttpOnly", "SameSite=lax"))

    assert client.post("/api/v1/auth/sign-out").status_code == 204
    again = client.post("/api/v1/auth/sign-out")
    assert again.status_code == 401 and again.json()["error"]["code"] == "not_signed_in"

    user, status = owner_row(
        services,
        database,
        "select u.id, u.status from identity.users u join identity.password_logins p"
        " on p.user_id = u.id where p.login_email = %s",
        [email],
    )
    assert status == "active"
    assert owner_row(
        services, database, "select count(*) from tenancy.organization_members where user_id = %s", [user]
    ) == (0,), "a new account belongs to no organization"
    assert owner_row(services, database, "select end_reason from identity.sessions where user_id = %s", [user]) == (
        "sign_out",
    )
    actions = owner_row(
        services,
        database,
        "select array_agg(action order by happened_at) from ops.audit_events where resource_id = %s",
        [str(user)],
    )[0]
    assert actions == ["account.sign_up", "account.verify_email", "account.sign_in"]


# Links work once, for a limited time, for one person and one purpose ------------------------------------------------


def test_a_link_used_twice_is_refused(control: Client, services: Services) -> None:
    client, email = control(), address()
    sign_up(client, email)
    link = token(mails(services, email)[-1])
    assert client.post("/api/v1/auth/verify-email", json={"token": link}).status_code == 204
    second = client.post("/api/v1/auth/verify-email", json={"token": link})
    assert second.status_code == 400 and second.json()["error"]["code"] == "link_not_valid"


def test_a_link_used_too_late_is_refused(control: Client, services: Services, database: tuple[str, Path]) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    link = token(mails(services, email)[-1])
    with services.connect(database[0]) as c:
        c.execute("update identity.one_time_tokens set expires_at = now() - interval '1 second' where used_at is null")
    r = client.post("/api/v1/auth/password/reset", json={"token": link, "password": NEW})
    assert r.status_code == 400 and r.json()["error"]["code"] == "link_not_valid"
    assert sign_in(client, email).status_code == 200, "the old password still works"


def test_the_links_last_24_hours_and_30_minutes(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client, email = control(), address()
    sign_up(client, email)
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    with services.connect(database[0]) as c:
        lasts: dict[str, int] = dict(
            c.execute(
                "select t.purpose, round(extract(epoch from t.expires_at - now()) / 60)"
                " from identity.one_time_tokens t join identity.password_logins p on p.user_id = t.user_id"
                " where p.login_email = %s and t.used_at is null",
                [email],
            ).fetchall()
        )
    assert lasts == {"verify_email": 24 * 60, "reset_password": 30}


def test_a_link_of_another_kind_is_refused(control: Client, services: Services) -> None:
    client, email = control(), address()
    sign_up(client, email)
    verify_link = token(mails(services, email)[-1])
    r = client.post("/api/v1/auth/password/reset", json={"token": verify_link, "password": NEW})
    assert r.status_code == 400 and r.json()["error"]["code"] == "link_not_valid"


def test_a_newer_link_replaces_the_older_one(control: Client, services: Services) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    older, newer = (token(t) for t in mails(services, email)[-2:])
    assert client.post("/api/v1/auth/password/reset", json={"token": older, "password": NEW}).status_code == 400
    assert client.post("/api/v1/auth/password/reset", json={"token": newer, "password": NEW}).status_code == 204


def test_a_link_changes_only_its_own_person(control: Client, services: Services) -> None:
    client, sara, omar = control(), address(), address()
    confirmed(client, services, sara)
    confirmed(client, services, omar)
    client.post("/api/v1/auth/password/forgot", json={"email": sara})
    link = token(mails(services, sara)[-1])
    assert client.post("/api/v1/auth/password/reset", json={"token": link, "password": NEW}).status_code == 204
    assert sign_in(client, sara, NEW).status_code == 200
    assert sign_in(client, omar, GOOD).status_code == 200, "the other person's password did not change"
    assert sign_in(client, omar, NEW).status_code == 401


def test_a_reset_ends_every_session_and_a_weak_password_keeps_the_link(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    assert sign_in(client, email).status_code == 200 and sign_in(client, email).status_code == 200
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    link = token(mails(services, email)[-1])
    weak = client.post("/api/v1/auth/password/reset", json={"token": link, "password": "password1234567"})
    assert weak.status_code == 422 and weak.json()["error"]["fields"] == {
        "password": "This password has appeared in a data leak. Choose another one."
    }
    assert client.post("/api/v1/auth/password/reset", json={"token": link, "password": NEW}).status_code == 204
    reasons = owner_row(
        services,
        database,
        "select array_agg(s.end_reason) from identity.sessions s join identity.password_logins p"
        " on p.user_id = s.user_id where p.login_email = %s",
        [email],
    )[0]
    assert reasons == ["password_change", "password_change"]
    assert sign_in(client, email).status_code == 401 and sign_in(client, email, NEW).status_code == 200


def verify(client: TestClient, text: str) -> int:
    return int(client.post("/api/v1/auth/verify-email", json={"token": token(text)}).status_code)


def test_someone_who_signs_up_first_cannot_choose_the_owner_s_password(control: Client, services: Services) -> None:
    client, email = control(), address()
    sign_up(client, email, NEW)  # someone else, who cannot read the mail
    sign_up(client, email, GOOD)  # the owner of the address
    first, own = mails(services, email)
    assert verify(client, own) == 204
    assert sign_in(client, email, GOOD).status_code == 200
    assert sign_in(client, email, NEW).status_code == 401, "the first sign-up's password must not open the account"
    assert verify(client, first) == 400, "once the address is confirmed, the other links are switched off"
    assert sign_in(client, email, GOOD).status_code == 200


def test_each_link_confirms_the_password_of_its_own_sign_up(control: Client, services: Services) -> None:
    client, email = control(), address()
    sign_up(client, email, GOOD)
    sign_up(client, email, NEW)
    first, _ = mails(services, email)
    assert verify(client, first) == 204
    assert sign_in(client, email, GOOD).status_code == 200 and sign_in(client, email, NEW).status_code == 401


def test_a_reset_before_confirming_switches_off_the_sign_up_links(control: Client, services: Services) -> None:
    client, email = control(), address()
    sign_up(client, email, NEW)  # someone else
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    sign_up_mail, reset_mail = mails(services, email)
    r = client.post("/api/v1/auth/password/reset", json={"token": token(reset_mail), "password": GOOD})
    assert r.status_code == 204
    assert verify(client, sign_up_mail) == 400, "an old sign-up link must not bring back the other password"
    assert sign_in(client, email, GOOD).status_code == 200 and sign_in(client, email, NEW).status_code == 401


def test_an_erased_account_answers_like_an_unknown_address(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.users set status = 'erased' where id ="
            " (select user_id from identity.password_logins where login_email = %s)",
            [email],
        )
    assert shown(sign_in(client, email)) == shown(sign_in(client, address()))
    assert shown(sign_in(client, email, NEW)) == shown(sign_in(client, address(), NEW))


# The same answer whether or not an account exists ------------------------------------------------------------------


def shown(r: Any) -> tuple[int, Any]:
    body = r.json() if r.content else None
    if isinstance(body, dict) and "error" in body:
        body["error"].pop("request_id")
    return r.status_code, body


def test_answers_for_known_and_unknown_addresses_are_equal(control: Client, services: Services) -> None:
    client, known = control(), address()
    confirmed(client, services, known)
    unknown = address()
    assert shown(client.post("/api/v1/auth/sign-up", json={"email": known, "password": GOOD, "display_name": "A"})) == (
        shown(client.post("/api/v1/auth/sign-up", json={"email": unknown, "password": GOOD, "display_name": "A"}))
    )
    assert shown(client.post("/api/v1/auth/password/forgot", json={"email": known})) == shown(
        client.post("/api/v1/auth/password/forgot", json={"email": address()})
    )
    assert (
        shown(sign_in(client, known, NEW))
        == shown(sign_in(client, address(), NEW))
        == (
            401,
            {
                "error": {
                    "message": "The email address or the password is wrong.",
                    "type": "authentication_error",
                    "param": None,
                    "code": "sign_in_failed",
                }
            },
        )
    )
    assert any("already have one" in m for m in mails(services, known)), "the owner of the address learns of it"


def test_answers_for_known_and_unknown_addresses_take_the_same_time(control: Client, services: Services) -> None:
    client = control(
        PUBLIC_ANSWER_SECONDS="0.5",
        SIGN_IN_SLOW_AFTER="1000",
        SIGN_IN_LOCK_AFTER="1000",
        SIGN_IN_ADDRESS_LIMIT="1000",
        REQUESTS_PER_ADDRESS="1000",
    )
    known = address()
    confirmed(client, services, known)

    def took(call: Callable[[], Any]) -> float:
        start = time.perf_counter()
        call()
        return time.perf_counter() - start

    calls = {
        "sign-in": (lambda: sign_in(client, known, NEW), lambda: sign_in(client, address(), NEW)),
        "sign-up": (
            lambda: client.post("/api/v1/auth/sign-up", json={"email": known, "password": GOOD, "display_name": "A"}),
            lambda: client.post(
                "/api/v1/auth/sign-up", json={"email": address(), "password": GOOD, "display_name": "A"}
            ),
        ),
        "forgot": (
            lambda: client.post("/api/v1/auth/password/forgot", json={"email": known}),
            lambda: client.post("/api/v1/auth/password/forgot", json={"email": address()}),
        ),
    }
    for name, (for_known, for_unknown) in calls.items():
        known_times = [took(for_known) for _ in range(6)]
        unknown_times = [took(for_unknown) for _ in range(6)]
        a, b = statistics.median(known_times), statistics.median(unknown_times)
        assert min(known_times + unknown_times) >= 0.5, name
        assert abs(a - b) < 0.05, f"{name}: {a:.3f}s for a known address, {b:.3f}s for an unknown one"


def at_once(count: int, call: Callable[[], Any]) -> list[Any]:
    """Sends count requests at the same moment, the way an attacker's script would."""
    start = threading.Barrier(count)

    def one() -> Any:
        start.wait()
        return call()

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(lambda _: one(), range(count)))


def test_a_sign_in_never_waits_for_a_lock_that_only_a_real_account_has(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    """Tries for one account must not wait for each other, or they take longer than tries for an unknown address."""
    client, email = control(), address()
    confirmed(client, services, email)
    with services.connect(database[0]) as holder, holder.transaction():
        holder.execute("select 1 from identity.password_logins where login_email = %s for update", [email])
        with ThreadPoolExecutor(1) as pool:
            answer = pool.submit(sign_in, client, email, NEW)
            assert answer.result(timeout=10).status_code == 401, "the wrong try was answered while the row was locked"


def test_answers_take_the_same_time_also_when_sent_at_once(control: Client, services: Services) -> None:
    # Ten password checks at once keep a small computer busy for longer than half a second, which adds noise that
    # has nothing to do with the account. A floor of one second covers that work, and anything that makes tries for
    # a real account wait for each other still shows.
    client = control(
        PUBLIC_ANSWER_SECONDS="1",
        SIGN_IN_SLOW_AFTER="1000",
        SIGN_IN_LOCK_AFTER="1000",
        SIGN_IN_ADDRESS_LIMIT="1000",
    )
    known = address()
    confirmed(client, services, known)

    def timed(email: str) -> Callable[[], float]:
        def call() -> float:
            begin = time.perf_counter()
            assert sign_in(client, email, NEW).status_code == 401
            return time.perf_counter() - begin

        return call

    for _ in range(3):
        known_times = at_once(10, timed(known))
        unknown_times = at_once(10, timed(address()))
        a, b = statistics.median(known_times), statistics.median(unknown_times)
        assert abs(a - b) < 0.1, f"{a:.3f}s for a known address, {b:.3f}s for an unknown one"
        assert abs(max(known_times) - max(unknown_times)) < 0.15, (known_times, unknown_times)


# Slowing down and locking --------------------------------------------------------------------------------------------


def test_repeated_wrong_passwords_slow_down_then_lock_the_account(control: Client, services: Services) -> None:
    client = control(SIGN_IN_SLOW_AFTER="2", SIGN_IN_SLOWEST_SECONDS="1", SIGN_IN_LOCK_AFTER="4")
    email = address()
    confirmed(client, services, email)
    times = []
    for _ in range(3):
        start = time.perf_counter()
        assert sign_in(client, email, NEW).status_code == 401
        times.append(time.perf_counter() - start)
    assert times[0] < 0.5 and times[2] >= 1.0, times
    assert sign_in(client, email, NEW).status_code == 401  # the 4th wrong try locks
    locked = sign_in(client, email)  # even the right password waits now
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "too_many_tries"
    assert 800 < int(locked.headers["retry-after"]) <= 900
    assert "Wait 15 minutes" in locked.json()["error"]["message"]


def test_tries_sent_at_once_cannot_get_past_the_lock(control: Client, services: Services) -> None:
    client = control(SIGN_IN_LOCK_AFTER="3", SIGN_IN_SLOW_AFTER="1000")
    email = address()
    confirmed(client, services, email)
    codes = at_once(10, lambda: sign_in(client, email, NEW).status_code)
    assert sorted(codes) == [401] * 3 + [429] * 7, "only 3 passwords may be tried"
    assert sign_in(client, email).status_code == 429


def test_tries_sent_at_once_cannot_get_past_the_address_limit(control: Client) -> None:
    client = control(SIGN_IN_ADDRESS_LIMIT="3", SIGN_IN_SLOW_AFTER="1000")
    codes = at_once(10, lambda: sign_in(client, address(), NEW).status_code)
    assert sorted(codes) == [401] * 3 + [429] * 7


def test_right_passwords_do_not_use_up_the_address_limit(control: Client, services: Services) -> None:
    client = control(SIGN_IN_ADDRESS_LIMIT="3")
    email = address()
    confirmed(client, services, email)
    assert [sign_in(client, email).status_code for _ in range(5)] == [200] * 5


def test_an_unknown_address_is_locked_the_same_way(control: Client) -> None:
    client, nobody = control(SIGN_IN_LOCK_AFTER="2"), address()
    assert [sign_in(client, nobody, NEW).status_code for _ in range(3)] == [401, 401, 429]


def test_too_many_wrong_tries_from_one_address_lock_that_address(control: Client, services: Services) -> None:
    client = control(SIGN_IN_ADDRESS_LIMIT="3")
    email = address()
    confirmed(client, services, email)
    assert [sign_in(client, address(), NEW).status_code for _ in range(3)] == [401, 401, 401]
    assert sign_in(client, email).status_code == 429, "this IP address is refused, even for a good password"
    other = control(SIGN_IN_ADDRESS_LIMIT="3")  # another IP address
    assert sign_in(other, email).status_code == 200


def test_a_reset_still_works_while_the_account_is_locked(control: Client, services: Services) -> None:
    client = control(SIGN_IN_LOCK_AFTER="2")
    email = address()
    confirmed(client, services, email)
    sign_in(client, email, "wrong-made-up-password")
    sign_in(client, email, "wrong-made-up-password")
    assert sign_in(client, email).status_code == 429
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    link = token(mails(services, email)[-1])
    assert client.post("/api/v1/auth/password/reset", json={"token": link, "password": NEW}).status_code == 204
    assert sign_in(client, email, NEW).status_code == 200


def test_mails_to_one_address_are_limited_without_saying_so(control: Client, services: Services) -> None:
    client, email = control(MAILS_PER_ADDRESS="2"), address()
    confirmed(client, services, email)  # one mail
    statuses = [client.post("/api/v1/auth/password/forgot", json={"email": email}).status_code for _ in range(3)]
    assert statuses == [202, 202, 202]
    time.sleep(0.5)
    assert len(mails(services, email)) == 2


def test_too_many_requests_from_one_address_are_refused(control: Client) -> None:
    client = control(REQUESTS_PER_ADDRESS="2")
    codes = [client.post("/api/v1/auth/password/forgot", json={"email": address()}).status_code for _ in range(3)]
    assert codes == [202, 202, 429]


# Passwords and secrets stay hidden -----------------------------------------------------------------------------------


def test_a_short_or_leaked_password_is_refused_at_sign_up(control: Client) -> None:
    client = control()
    for password, said in (("short-made-up", "at least 15"), ("password1234567", "data leak")):
        r = client.post("/api/v1/auth/sign-up", json={"email": address(), "password": password, "display_name": "A"})
        assert r.status_code == 422 and said in r.json()["error"]["fields"]["password"]
        assert password not in r.text


def test_no_password_or_link_is_stored_or_logged(
    control: Client, services: Services, database: tuple[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    client.post("/api/v1/auth/password/forgot", json={"email": email})
    link = token(mails(services, email)[-1])
    sign_in(client, email, NEW)
    with services.connect(database[0]) as c:
        everything = " ".join(
            str(row)
            for table in (
                "identity.password_logins",
                "identity.one_time_tokens",
                "ops.audit_events",
                "identity.sessions",
            )
            for row in c.execute(sql.SQL("select * from {}").format(sql.SQL(table))).fetchall()
        )
    logs = capsys.readouterr()
    for secret in (GOOD, NEW, link):
        assert secret not in everything and secret not in logs.out + logs.err


def test_sign_out_needs_a_valid_cookie(control: Client) -> None:
    client = control()
    client.cookies.set("__Host-session", "v1.made-up.not-signed")
    r = client.post("/api/v1/auth/sign-out")
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_signed_in"


def test_the_sign_in_login_reaches_no_customer_data(services: Services, database: tuple[str, Path]) -> None:
    name, logins = database
    password = (logins / "app_sign_in").read_text(encoding="utf-8")
    with services.connect(name, "app_sign_in", password) as c:
        for table in ("tenancy.projects", "usage.requests", "gateway.api_keys", "gateway.provider_accounts"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql.SQL("select count(*) from {}").format(sql.SQL(table)))
