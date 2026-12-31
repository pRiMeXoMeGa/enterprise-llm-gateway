"""Step 1.07: the first setup of a new region, from an empty database to a working platform owner.

Each test gets an empty database of its own, because a region has only one first owner.
"""

import os
import re
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from psycopg import sql

from conftest import (
    GOOD,
    Client,
    Services,
    address,
    app_code,
    at_once,
    control_env,
    login_env,
    mails,
    migrated,
    owner_row,
    sign_in,
    token,
    with_app,
)

SETUP = "/api/v1/setup"


@pytest.fixture
def database(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    """An empty, up-to-date database for each test, replacing the shared one."""
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name, migrated(services, name, tmp_path_factory.mktemp("logins"))
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def new_link(services: Services, database: tuple[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> int:
    """Runs the server command. Returns its exit code; the link it printed is in capsys."""
    from llm_control.settings import ControlSettings
    from llm_control.setup_link import main
    from llm_shared.settings import load

    name, logins = database
    env = control_env(
        tmp_path / f"command-{secrets.token_hex(3)}",
        **login_env(services, name),
        SIGN_IN_DATABASE_PASSWORD_FILE=str(logins / "app_sign_in"),
        VALKEY_HOST=services.valkey_host,
    )
    return main(load(ControlSettings, env))


def link_token(printed: str) -> str:
    found = re.search(r"https://uae\.example\.com/setup#token=([A-Za-z0-9_-]+)", printed)
    assert found is not None, printed
    return found.group(1)


def make_owner(client: Any, link: str, email: str) -> Any:
    return client.post(
        f"{SETUP}/owner", json={"token": link, "display_name": "Layla", "email": email, "password": GOOD}
    )


@pytest.fixture
def link(services: Services, database: tuple[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert new_link(services, database, tmp_path, capsys) == 0
    return link_token(capsys.readouterr().out)


def test_done_when_an_empty_copy_gets_a_working_platform_owner_without_a_default_password(
    control: Client, services: Services, database: tuple[str, Path], link: str
) -> None:
    accounts = owner_row(services, database, "select count(*) from identity.password_logins", [])
    assert accounts == (0,), "a new copy has no account and so no default password"

    owner = control()
    opened = owner.post(f"{SETUP}/open", json={"token": link})
    assert opened.status_code == 200 and opened.json()["region"] == "uae"
    owner_email, helper_email = address(), address()
    assert make_owner(owner, link, owner_email).status_code == 201
    me = owner.get("/api/v1/me").json()
    assert me["user"]["status"] == "active"
    # What the website needs to know to lead the owner on: the app comes first, then the emergency account.
    assert (me["platform_owner"], me["has_second_step"], me["second_step_needed"]) == (True, False, True)
    assert me["region_setup_finished"] is False

    # Part 2: nothing but the second step, until it is added.
    early = owner.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": helper_email})
    assert early.status_code == 403 and early.json()["error"]["code"] == "second_step_setup_needed"
    secret, _ = with_app(owner)
    me = owner.get("/api/v1/me").json()
    assert (me["has_second_step"], me["second_step_needed"], me["region_setup_finished"]) == (True, False, False)

    # Part 3: the emergency account, held by another person.
    r = owner.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": helper_email})
    assert r.status_code == 202, r.text
    assert owner.get("/api/v1/me").json()["region_setup_finished"] is True
    chosen = token(mails(services, helper_email)[-1])
    helper = control()
    assert helper.post("/api/v1/auth/password/reset", json={"token": chosen, "password": GOOD}).status_code == 204
    assert sign_in(helper, helper_email).json() == {"status": "signed_in"}
    assert helper.patch("/api/v1/me", json={"display_name": "Omar"}).status_code == 403, "needs a second step first"
    with_app(helper)

    # Every sign-in of the emergency account alerts every platform owner.
    alert = [m for m in mails(services, owner_email) if "emergency account" in m]
    assert alert and '"Omar"' in alert[-1]
    owners = owner_row(
        services,
        database,
        "select count(*), count(*) filter (where is_emergency_account) from identity.platform_owners",
        [],
    )
    assert owners == (2, 1)

    # The owner signs in again later with a password and a code.
    later = control()
    assert sign_in(later, owner_email).json() == {"status": "second_factor_needed"}
    assert later.post("/api/v1/auth/second-factor", json={"code": app_code(secret, 1)}).status_code == 204


def test_setup_is_finished_only_with_a_second_step_and_an_emergency_account(
    control: Client, services: Services, database: tuple[str, Path], link: str, tmp_path: Path
) -> None:
    from llm_control.accounts import Accounts
    from llm_control.database import Database
    from llm_control.first_setup import FirstSetup
    from llm_control.second_steps import SecondSteps
    from llm_control.sessions import SessionLimits
    from llm_control.settings import ControlSettings
    from llm_shared.secret_store import open_store
    from llm_shared.settings import load

    name, logins = database
    settings = load(
        ControlSettings,
        control_env(
            tmp_path / "check", **login_env(services, name), SIGN_IN_DATABASE_PASSWORD_FILE=str(logins / "app_sign_in")
        ),
    )
    db = Database(settings.login("app_sign_in", settings.sign_in_database_password), size=1)
    from datetime import timedelta

    limits = SessionLimits(timedelta(hours=12), timedelta(days=30))
    setup = FirstSetup(
        db, Accounts(db, limits, SecondSteps(db, open_store(settings, writable=False), "uae")), limits, "uae"
    )
    try:
        owner = control()
        assert not setup.finished()
        make_owner(owner, link, address())
        assert not setup.finished()
        with_app(owner)
        assert not setup.finished()
        owner.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": address()})
        assert setup.finished()
    finally:
        db.close()


def test_the_setup_link_fails_after_use(control: Client, link: str) -> None:
    client = control()
    assert make_owner(client, link, address()).status_code == 201
    again = control()
    assert again.post(f"{SETUP}/open", json={"token": link}).status_code == 400
    r = make_owner(again, link, address())
    assert r.status_code == 400 and r.json()["error"]["code"] == "link_not_valid"


def test_the_setup_link_fails_after_an_hour(
    control: Client, services: Services, database: tuple[str, Path], link: str
) -> None:
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.setup_links set created_at = now() - interval '61 minutes',"
            " expires_at = now() - interval '1 minute'"
        )
    client = control()
    assert client.post(f"{SETUP}/open", json={"token": link}).status_code == 400
    assert make_owner(client, link, address()).status_code == 400


def test_no_link_is_made_and_none_works_once_an_owner_exists(
    control: Client,
    services: Services,
    database: tuple[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    link: str,
) -> None:
    assert new_link(services, database, tmp_path, capsys) == 0
    second = link_token(capsys.readouterr().out)
    client = control()
    assert client.post(f"{SETUP}/open", json={"token": link}).status_code == 400, "a new link switches off the older"
    assert make_owner(client, second, address()).status_code == 201

    assert new_link(services, database, tmp_path, capsys) == 1
    printed = capsys.readouterr()
    assert "already has a platform owner" in printed.err and "token=" not in printed.out


def test_an_open_link_stops_working_once_an_owner_exists_another_way(
    control: Client, services: Services, database: tuple[str, Path], link: str
) -> None:
    with services.connect(database[0]) as c:  # for example, made-up example data that brings its own owner
        c.execute(
            "with u as (insert into identity.users (display_name, contact_email, status)"
            " values ('Layla', 'made-up-owner@northwind.example', 'active') returning id)"
            " insert into identity.platform_owners (user_id) select id from u"
        )
    assert control().post(f"{SETUP}/open", json={"token": link}).status_code == 400
    assert make_owner(control(), link, address()).status_code == 400


def test_two_owners_at_the_same_moment_make_only_one(control: Client, link: str) -> None:
    clients = iter([control(), control()])
    codes = sorted(r.status_code for r in at_once(2, lambda: make_owner(next(clients), link, address())))
    assert codes == [201, 400]


def test_the_owners_password_follows_the_rules(control: Client, link: str) -> None:
    client = control()
    r = client.post(
        f"{SETUP}/owner", json={"token": link, "display_name": "Layla", "email": address(), "password": "short"}
    )
    assert r.status_code == 422
    assert make_owner(client, link, address()).status_code == 201, "a refused password does not use up the link"


def test_only_a_platform_owner_names_an_emergency_account(control: Client, services: Services, link: str) -> None:
    from conftest import confirmed

    someone, email = control(), address()
    confirmed(someone, services, email)
    sign_in(someone, email)
    with_app(someone)
    r = someone.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": address()})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_allowed"


def test_an_emergency_account_needs_its_own_address(control: Client, link: str) -> None:
    owner, email = control(), address()
    make_owner(owner, link, email)
    with_app(owner)
    r = owner.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": email})
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


def test_the_link_is_never_in_the_logs(control: Client, link: str, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    client = control()
    client.post(f"{SETUP}/open", json={"token": link})
    make_owner(client, link, address())
    assert link not in caplog.text
    assert os.environ.get("NO_SUCH_SETTING") is None


def test_nobody_can_take_over_an_emergency_account_by_signing_up_with_its_address(
    control: Client, services: Services, link: str
) -> None:
    """Review of 1.07: a new emergency account's address counts as confirmed, so only its own link sets a password."""
    owner, helper_email = control(), address()
    make_owner(owner, link, address())
    with_app(owner)
    assert (
        owner.post(f"{SETUP}/emergency-account", json={"display_name": "Omar", "email": helper_email}).status_code
        == 202
    )
    stranger = control()
    r = stranger.post(
        "/api/v1/auth/sign-up",
        json={"email": helper_email, "password": "a-strangers-own-long-password", "display_name": "X"},
    )
    assert r.status_code == 202
    texts = mails(services, helper_email)
    assert len(texts) == 2 and "you already have one" in texts[-1] and "#token=" not in texts[-1]
    assert sign_in(stranger, helper_email, "a-strangers-own-long-password").status_code == 401
    assert (
        control().post("/api/v1/auth/password/reset", json={"token": token(texts[0]), "password": GOOD}).status_code
        == 204
    )
