"""The start check: a copy stops if its database, region row, locations or providers do not match its region."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import AnyHttpUrl, SecretStr

from conftest import Services, control_env, migrated
from llm_control.database import Database
from llm_control.region_check import check_region
from llm_control.settings import ControlSettings, LoginSettings
from llm_shared.region import load_region
from llm_shared.settings import SettingsError, StartRefused, load

LOCAL = AnyHttpUrl("http://localhost:8080")


def platform(services: Services, database: str, logins: Path) -> Database:
    return Database(
        LoginSettings(
            database_host=services.postgres_host,
            database_port=services.postgres_port,
            database_name=database,
            database_user="app_platform",
            database_password=SecretStr((logins / "app_platform").read_text(encoding="utf-8")),
        ),
        size=1,
    )


def problems(db: Database, region: str = "uae", url: AnyHttpUrl = LOCAL) -> list[str]:
    try:
        check_region(db, load_region(region), url, trial=True)
    except StartRefused as e:
        return e.problems
    return []


# With the database ---------------------------------------------------------------------------------------------


@pytest.mark.services
def test_the_first_start_writes_the_region_row_and_the_trial_place_with_audit_entries(
    services: Services, tmp_path: Path, fresh_database: str
) -> None:
    db = platform(services, fresh_database, migrated(services, fresh_database, tmp_path / "logins"))
    try:
        assert problems(db) == []
        assert problems(db) == [], "a later start with the same settings passes"
    finally:
        db.close()
    with services.connect(fresh_database) as c:
        assert c.execute("select code, web_address, time_zone, currency, is_trial from ops.region").fetchall() == [
            ("uae", "http://localhost:8080", "Asia/Dubai", "AED", True)
        ]
        assert c.execute(
            "select organization_id, actor_kind, action, after_value->>'code' from ops.audit_events order by position"
        ).fetchall() == [
            (None, "system", "region.create", "uae"),
            (None, "system", "location.create", "this-computer"),
        ]
        # A trial starts with the test model's place, "this computer", so the test model can be used at once.
        assert c.execute("select code, trial_only from ops.approved_locations").fetchall() == [("this-computer", True)]


@pytest.mark.services
def test_a_copy_that_is_no_trial_gets_no_trial_place(services: Services, tmp_path: Path, fresh_database: str) -> None:
    db = platform(services, fresh_database, migrated(services, fresh_database, tmp_path / "logins"))
    try:
        check_region(db, load_region("uae"), LOCAL, trial=False)
    finally:
        db.close()
    with services.connect(fresh_database) as c:
        assert c.execute("select count(*) from ops.approved_locations").fetchone() == (0,)


@pytest.mark.services
def test_a_database_of_another_region_stops_the_start(services: Services, tmp_path: Path, fresh_database: str) -> None:
    db = platform(services, fresh_database, migrated(services, fresh_database, tmp_path / "logins"))
    try:
        problems(db, "uae")
        found = problems(db, "eu")
        moved = problems(db, "uae", AnyHttpUrl("https://other.example.com"))
    finally:
        db.close()
    assert [p.split(" is ")[0] for p in found] == [
        "The database belongs to a copy whose region",
        "The database belongs to a copy whose time zone",
        "The database belongs to a copy whose currency",
    ]
    assert moved == [
        "The database belongs to a copy whose web address is 'http://localhost:8080', but PUBLIC_URL says"
        " 'https://other.example.com'. A copy never moves to another region."
    ]
    with services.connect(fresh_database) as c:
        assert c.execute("select count(*) from ops.audit_events").fetchone() == (2,), "a refused start writes nothing"


@pytest.mark.services
def test_an_approved_location_outside_the_file_stops_the_start(
    services: Services, tmp_path: Path, fresh_database: str
) -> None:
    db = platform(services, fresh_database, migrated(services, fresh_database, tmp_path / "logins"))
    try:
        problems(db)
        with services.connect(fresh_database) as c:
            c.execute(
                "insert into ops.approved_locations (code, description, checked_at, source_url)"
                " values ('aws-eu-west-1', 'Amazon in Ireland', now(), 'https://example.com')"
            )
            c.execute("update ops.approved_locations set trial_only = false where code = 'this-computer'")
        found = problems(db)
    finally:
        db.close()
    assert [p.split("'")[1] for p in found] == ["aws-eu-west-1", "this-computer"], (
        "the test model's place is allowed only as a trial location"
    )


@pytest.mark.services
def test_a_provider_outside_the_region_stops_the_start(services: Services, tmp_path: Path, fresh_database: str) -> None:
    from llm_control.example_data import load_example_data

    db = platform(services, fresh_database, migrated(services, fresh_database, tmp_path / "logins"))
    try:
        problems(db)
        load_example_data(
            host=services.postgres_host,
            port=services.postgres_port,
            database=fresh_database,
            owner=services.owner,
            owner_password=services.owner_password,
        )
        assert problems(db) == [], "the example data uses only the built-in test model"
        with services.connect(fresh_database) as c:
            c.execute(
                "update gateway.provider_accounts set endpoint_host = 'eu.api.openai.com' where ctid ="
                " (select ctid from gateway.provider_accounts limit 1)"
            )
        found = problems(db)
    finally:
        db.close()
    assert len(found) == 1 and "'eu.api.openai.com', which is not a provider address of the uae region" in found[0]


# Before the database: the settings ------------------------------------------------------------------------------


def test_a_mail_server_outside_the_region_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(SettingsError) as caught:
        load(
            ControlSettings, control_env(tmp_path, MAIL_SERVICE="smtp", SMTP_HOST="smtp.mail-in-another-region.example")
        )
    assert caught.value.problems[0].startswith("SMTP_HOST points at 'smtp.mail-in-another-region.example'")


def test_a_test_model_outside_the_region_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match=r"TEST_MODEL_URL points at 'models\.example\.org'"):
        load(ControlSettings, control_env(tmp_path, TEST_MODEL_URL="https://models.example.org"))


UNKNOWN_REGION = ({"REGION": "mars", "REGION_FILE": ""}, "REGION is 'mars', but there is no settings file for it")
FOREIGN_VALKEY = (
    {"VALKEY_HOST": "cache.eu-central.example.org"},
    "VALKEY_HOST points at 'cache.eu-central.example.org'",
)
WRONG_REGION = [
    *[(m, *UNKNOWN_REGION) for m in ("llm_control", "llm_control.worker", "llm_gateway", "llm_test_model")],
    *[(m, *FOREIGN_VALKEY) for m in ("llm_control", "llm_control.worker", "llm_gateway")],  # the test model has none
]


@pytest.mark.parametrize(("module", "setting", "said"), WRONG_REGION)
def test_every_part_refuses_to_start_in_the_wrong_region(
    tmp_path: Path, module: str, setting: dict[str, str], said: str
) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TEST_", "REGION", "VALKEY", "DATABASE"))}
    started = subprocess.run(  # noqa: S603  (this Python, with a fixed module name)
        [sys.executable, "-m", module],
        env={**env, **control_env(tmp_path), **setting},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert started.returncode == 2, started.stderr
    assert said in started.stderr


def test_control_stops_when_the_database_cannot_be_reached(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TEST_", "REGION", "DATABASE"))}
    started = subprocess.run(
        [sys.executable, "-m", "llm_control"],
        env={**env, **control_env(tmp_path), "DATABASE_HOST": "127.0.0.1", "DATABASE_PORT": "1"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert started.returncode == 2, started.stderr
    assert "The database cannot be reached with the platform login" in started.stderr
    assert "made-up" not in started.stderr, "no password in the message"
