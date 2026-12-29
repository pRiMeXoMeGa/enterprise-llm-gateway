"""The optional example data: made-up companies, people and requests from the designs."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from pydantic import AnyHttpUrl, SecretStr

from conftest import ROOT, Services
from llm_control.database import Database
from llm_control.example_data import ExampleDataRefused, load_example_data
from llm_control.init_secrets import LOGINS
from llm_control.migrate import migrate
from llm_control.region_check import check_region
from llm_control.settings import LoginSettings
from llm_shared.region import load_region

pytestmark = pytest.mark.services


def row(c: psycopg.Connection, query: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...]:
    found = c.execute(query.encode(), params).fetchone()
    assert found is not None
    return tuple(found)


def prepared(services: Services, tmp_path: Path, database: str) -> Path:
    for i, login in enumerate(LOGINS):
        (tmp_path / login).write_text(f"made-up-test-password-{i}", encoding="utf-8")
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=ROOT / "database" / "migrations",
        logins=tmp_path,
    )
    # Control writes the region row on its first start; the example data comes after.
    db = Database(
        LoginSettings(
            database_host=services.postgres_host,
            database_port=services.postgres_port,
            database_name=database,
            database_user="app_platform",
            database_password=SecretStr((tmp_path / "app_platform").read_text(encoding="utf-8")),
        )
    )
    try:
        check_region(db, load_region("uae"), AnyHttpUrl("http://localhost:8080"), trial=False)
    finally:
        db.close()
    return tmp_path


def run(services: Services, database: str) -> None:
    load_example_data(
        host=services.postgres_host,
        port=services.postgres_port,
        database=database,
        owner=services.owner,
        owner_password=services.owner_password,
    )


def test_the_example_data_fills_every_part(services: Services, tmp_path: Path, fresh_database: str) -> None:
    prepared(services, tmp_path, fresh_database)
    run(services, fresh_database)
    with services.connect(fresh_database) as c:
        assert row(c, "select count(*) from tenancy.organizations")[0] == 4
        assert (
            row(c, "select count(*) from tenancy.projects")[0] >= 2
            and row(c, "select count(*) from tenancy.teams")[0] >= 2
        )
        assert (
            row(c, "select count(*) from gateway.deployments")[0] >= 2
            and row(c, "select count(*) from gateway.routes")[0] >= 2
        )
        assert row(c, "select count(*) from usage.requests")[0] >= 1000
        assert row(c, "select count(*) from usage.attempts")[0] > row(c, "select count(*) from usage.requests")[0], (
            "some requests needed a fallback"
        )
        assert row(c, "select bool_and(is_trial) from ops.region") == (True,)


def test_costs_add_up_exactly(services: Services, tmp_path: Path, fresh_database: str) -> None:
    prepared(services, tmp_path, fresh_database)
    run(services, fresh_database)
    with services.connect(fresh_database) as c:
        lines, attempts, requests = row(
            c,
            "select (select sum(cost_usd) from usage.cost_lines), (select sum(cost_usd) from usage.attempts),"
            " (select sum(cost_usd) from usage.requests)",
        )
    assert lines == attempts == requests and requests > 0


def test_nobody_can_sign_in_with_a_default_password(services: Services, tmp_path: Path, fresh_database: str) -> None:
    prepared(services, tmp_path, fresh_database)
    run(services, fresh_database)
    with services.connect(fresh_database) as c:
        assert row(c, "select count(*) from identity.password_logins") == (0,)


def test_each_customer_sees_only_its_own_example_data(services: Services, tmp_path: Path, fresh_database: str) -> None:
    logins = prepared(services, tmp_path, fresh_database)
    run(services, fresh_database)
    with services.connect(fresh_database) as owner:
        northwind, own = row(
            owner,
            "select o.id::text, array_agg(p.name order by p.name) from tenancy.organizations o"
            " join tenancy.projects p on p.organization_id = o.id where o.slug = 'northwind' group by o.id",
        )
        others = row(owner, "select count(*) from tenancy.projects where organization_id <> %s", (northwind,))[0]
        assert others > 0
    with services.connect(fresh_database, "app_control", (logins / "app_control").read_text(encoding="utf-8")) as c:
        assert row(c, "select count(*) from tenancy.projects") == (0,), "no organization set: nothing visible"
        with c.transaction():
            c.execute("select set_config('app.organization_id', %s, true)", (northwind,))
            seen = row(c, "select array_agg(name order by name) from tenancy.projects")[0]
    assert seen == own


def test_a_second_run_is_refused(services: Services, tmp_path: Path, fresh_database: str) -> None:
    prepared(services, tmp_path, fresh_database)
    run(services, fresh_database)
    with pytest.raises(ExampleDataRefused, match="already holds data"):
        run(services, fresh_database)


def test_the_example_data_waits_for_control_to_set_up_the_region(
    services: Services, tmp_path: Path, fresh_database: str
) -> None:
    for i, login in enumerate(LOGINS):
        (tmp_path / login).write_text(f"made-up-test-password-{i}", encoding="utf-8")
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=fresh_database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=ROOT / "database" / "migrations",
        logins=tmp_path,
    )
    with pytest.raises(ExampleDataRefused, match="Start the product once first"):
        run(services, fresh_database)
