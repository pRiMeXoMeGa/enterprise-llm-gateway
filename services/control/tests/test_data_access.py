"""The one way into the database: customers stay apart, and every change is saved with its audit entry."""

import re
import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from pydantic import AnyHttpUrl, SecretStr

from conftest import ROOT, Services, migrated
from llm_control.database import SYSTEM, Actor, Database, MissingAudit
from llm_control.example_data import load_example_data
from llm_control.init_secrets import LOGINS
from llm_control.region_check import check_region
from llm_control.settings import LoginSettings
from llm_shared.region import load_region

pytestmark = pytest.mark.services
SCHEMAS = ("identity", "tenancy", "catalog", "gateway", "usage", "ops")


@dataclass
class Copy:
    """A database with the example data, and the passwords of every login."""

    services: Services
    name: str
    logins: Path
    northwind: uuid.UUID
    falcon: uuid.UUID

    def db(self, login: str, size: int = 2) -> Database:
        password = SecretStr((self.logins / login).read_text(encoding="utf-8"))
        return Database(
            LoginSettings(
                database_host=self.services.postgres_host,
                database_port=self.services.postgres_port,
                database_name=self.name,
                database_user=login,
                database_password=password,
            ),
            size=size,
        )

    def owner(self) -> psycopg.Connection:
        return self.services.connect(self.name)

    def raw(self, login: str) -> psycopg.Connection:
        return self.services.connect(self.name, login, (self.logins / login).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def copy(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Copy]:
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        logins = migrated(services, name, tmp_path_factory.mktemp("logins"))
        platform = Copy(services, name, logins, uuid.UUID(int=0), uuid.UUID(int=0)).db("app_platform")
        check_region(platform, load_region("uae"), AnyHttpUrl("http://localhost:8080"), trial=True)
        platform.close()
        load_example_data(
            host=services.postgres_host,
            port=services.postgres_port,
            database=name,
            owner=services.owner,
            owner_password=services.owner_password,
        )
        with services.connect(name) as c:
            ids: dict[str, uuid.UUID] = dict(c.execute("select slug, id from tenancy.organizations").fetchall())
        yield Copy(services, name, logins, ids["northwind"], ids["falcon"])
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def customer_tables(c: psycopg.Connection) -> list[tuple[str, str]]:
    return c.execute(
        """select n.nspname, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
           join pg_attribute a on a.attrelid = c.oid and a.attname = 'organization_id' and not a.attisdropped
           where c.relkind = 'r' and n.nspname = any(%s) order by 1, 2""",
        [list(SCHEMAS)],
    ).fetchall()


def one(tx_rows: list[dict[str, Any]]) -> Any:
    assert len(tx_rows) == 1
    return next(iter(tx_rows[0].values()))


PROJECT = "select id, name from tenancy.projects where organization_id = %s order by name limit 1"


def a_project(copy: Copy, organization: uuid.UUID) -> tuple[uuid.UUID, str]:
    with copy.owner() as c:
        found = c.execute(PROJECT, [organization]).fetchone()
    assert found is not None
    return found[0], found[1]


def audit_count(copy: Copy, organization: uuid.UUID | None) -> int:
    with copy.owner() as c:
        found = c.execute(
            "select count(*) from ops.audit_events where organization_id is not distinct from %s", [organization]
        ).fetchone()
    assert found is not None
    return int(found[0])


ALICE = Actor("user", uuid.UUID("0190a8f4-0000-7000-8000-00000000a11c"), "203.0.113.7", uuid.uuid7())


# Customers stay apart --------------------------------------------------------------------------------------


def test_without_an_organization_every_customer_table_is_empty(copy: Copy) -> None:
    with copy.owner() as owner:
        tables = customer_tables(owner)
        filled = [
            t
            for t in tables
            if owner.execute(
                sql.SQL("select exists (select from {}.{})").format(sql.Identifier(t[0]), sql.Identifier(t[1]))
            ).fetchone()
            == (True,)
        ]
        # Policies that are not "own organization" were made on purpose for work across the region.
        region_wide = set(
            owner.execute(
                "select schemaname, tablename, r from pg_policies, unnest(roles) r"
                " where policyname <> 'own_organization'"
            ).fetchall()
        )
    # The example data fills about half of the tables. database/tests/checks.sql covers the policy of every table.
    assert len(tables) > 50 and len(filled) >= 20, "the test sees real rows, so an empty answer means something"
    checked = 0
    for login in LOGINS:
        with copy.raw(login) as c:
            for schema, table in filled:
                may_read = c.execute("select has_table_privilege(%s, 'select')", [f"{schema}.{table}"]).fetchone()
                if (schema, table, login) in region_wide or may_read != (True,):
                    continue
                rows = c.execute(
                    sql.SQL("select count(*) from {}.{}").format(sql.Identifier(schema), sql.Identifier(table))
                ).fetchone()
                assert rows == (0,), f"{login} sees {schema}.{table} without an organization"
                checked += 1
    assert checked > 60
    for login in ("app_control", "app_worker", "app_reporting"):
        with copy.raw(login) as c:
            assert c.execute("select count(*) from tenancy.organizations").fetchone() == (0,), login


def test_the_platform_login_never_sees_requests(copy: Copy) -> None:
    with copy.raw("app_platform") as c:
        for table in ("requests", "attempts", "cost_lines", "request_contents"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql.SQL("select count(*) from usage.{}").format(sql.Identifier(table)))


def test_a_transaction_shows_only_its_own_organization(copy: Copy) -> None:
    db = copy.db("app_control")
    try:
        with db.read(copy.northwind, ALICE) as tx:
            seen = {r["organization_id"] for r in tx.rows("select organization_id from tenancy.projects")}
            assert seen == {copy.northwind}
            assert one(tx.rows("select count(*) from tenancy.projects where organization_id = %s", [copy.falcon])) == 0
            assert one(tx.rows("select count(*) from usage.requests where organization_id = %s", [copy.falcon])) == 0
            assert one(tx.rows("select count(*) from usage.requests")) > 0
    finally:
        db.close()


def test_customer_a_cannot_change_customer_b(copy: Copy) -> None:
    falcon_project, name = a_project(copy, copy.falcon)
    db = copy.db("app_control")
    try:
        with db.change(copy.northwind, ALICE) as tx:
            changed = tx.execute("update tenancy.projects set name = 'Taken over' where id = %s", [falcon_project])
            tx.audit("project.change", "project", falcon_project)
        assert changed == 0, "the row is invisible, so nothing changes"
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.change(copy.northwind, ALICE) as tx:
            tx.execute(
                "insert into tenancy.projects (organization_id, name, owner_id) values (%s, 'Planted', %s)",
                [copy.falcon, ALICE.id],
            )
    finally:
        db.close()
    assert a_project(copy, copy.falcon)[1] == name


def test_customer_a_cannot_write_an_audit_entry_for_customer_b(copy: Copy) -> None:
    before = audit_count(copy, copy.falcon)
    db = copy.db("app_control")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.change(copy.northwind, ALICE) as tx:
            tx.execute(
                "insert into ops.audit_events (organization_id, actor_kind, action, is_write, resource_kind)"
                " values (%s, 'system', 'planted', true, 'project')",
                [copy.falcon],
            )
    finally:
        db.close()
    assert audit_count(copy, copy.falcon) == before


# There is no way around the organization ----------------------------------------------------------------------


def test_a_transaction_needs_an_organization(copy: Copy) -> None:
    db = copy.db("app_control")
    try:
        for missing in (None, "", str(copy.northwind)):
            with pytest.raises(TypeError, match="needs the organization"):
                db.read(missing, ALICE)  # type: ignore[arg-type]
            with pytest.raises(TypeError, match="needs the organization"):
                db.change(missing, ALICE)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="not named in REGION_WIDE"):
            db.region_wide("anything", SYSTEM)
        with pytest.raises(PermissionError, match="app_control may not"):
            db.region_wide("region.start_check", SYSTEM)
    finally:
        db.close()


def test_the_organization_does_not_outlive_its_transaction(copy: Copy) -> None:
    db = copy.db("app_control", size=1)
    query = "select pg_backend_pid() as pid, current_setting('app.organization_id', true) as org"
    try:
        with db.read(copy.northwind, ALICE) as tx:
            first = tx.rows(query)[0]
            assert first["org"] == str(copy.northwind)
        with db._open(None, SYSTEM, writable=False) as tx:  # only to look at the same connection afterwards
            after = tx.rows(query)[0]
            assert one(tx.rows("select count(*) from tenancy.projects")) == 0
    finally:
        db.close()
    assert after["pid"] == first["pid"], "the same connection was used again"
    assert after["org"] in ("", None)


def test_a_read_cannot_change_anything(copy: Copy) -> None:
    db = copy.db("app_control")
    try:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction), db.read(copy.northwind, ALICE) as tx:
            tx.execute("update tenancy.projects set name = name")
    finally:
        db.close()


def test_a_person_s_id_is_set_for_the_transaction(copy: Copy) -> None:
    db = copy.db("app_control")
    try:
        with db.read(copy.northwind, ALICE) as tx:
            assert one(tx.rows("select ops.current_user_id()")) == ALICE.id
        with db.read(copy.northwind, SYSTEM) as tx:
            assert one(tx.rows("select ops.current_user_id()")) is None
    finally:
        db.close()


def test_an_actor_must_be_complete() -> None:
    with pytest.raises(ValueError):
        Actor("user")
    with pytest.raises(ValueError):
        Actor("system", uuid.uuid7())


# The change and its audit entry --------------------------------------------------------------------------------


def test_a_change_is_saved_with_its_audit_entry(copy: Copy) -> None:
    project, old = a_project(copy, copy.northwind)
    before = audit_count(copy, copy.northwind)
    db = copy.db("app_control")
    try:
        with db.change(copy.northwind, ALICE) as tx:
            tx.execute("update tenancy.projects set name = %s where id = %s", [old + " (new)", project])
            tx.audit(
                "project.change",
                "project",
                project,
                before={"name": old},
                after={"name": old + " (new)", "api_key": "made-up-secret-value", "budget": "120.50"},
                reason="Made-up rename",
            )
        with db.change(copy.northwind, ALICE) as tx:
            tx.execute("update tenancy.projects set name = %s where id = %s", [old, project])
            tx.audit("project.change", "project", project, before={"name": old + " (new)"}, after={"name": old})
    finally:
        db.close()
    assert audit_count(copy, copy.northwind) == before + 2
    with copy.owner() as c:
        entry = c.execute(
            "select actor_kind, actor_id, action, resource_kind, resource_id, before_value, after_value, reason,"
            " host(ip_address), session_id from ops.audit_events where organization_id = %s and position = %s",
            [copy.northwind, before + 1],
        ).fetchone()
        intact = c.execute("select * from ops.first_broken_audit_entry(%s)", [copy.northwind]).fetchall()
    assert entry == (
        "user",
        ALICE.id,
        "project.change",
        "project",
        str(project),
        {"name": old},
        {"name": old + " (new)", "api_key": "[removed]", "budget": "120.50"},
        "Made-up rename",
        "203.0.113.7",
        ALICE.session_id,
    )
    assert intact == [], "the chain of fingerprints is unbroken"


def test_a_failed_change_leaves_no_audit_entry(copy: Copy) -> None:
    project, _ = a_project(copy, copy.northwind)
    before = audit_count(copy, copy.northwind)
    db = copy.db("app_control")
    try:
        with pytest.raises(psycopg.errors.CheckViolation), db.change(copy.northwind, ALICE) as tx:
            tx.audit("project.change", "project", project, after={"status": "gone"})
            tx.execute("update tenancy.projects set status = 'gone' where id = %s", [project])
    finally:
        db.close()
    assert audit_count(copy, copy.northwind) == before


def test_a_failed_audit_entry_undoes_the_change(copy: Copy) -> None:
    project, name = a_project(copy, copy.northwind)
    with copy.owner() as c:
        c.execute(
            "create function public.refuse_audit() returns trigger language plpgsql as"
            " $$ begin raise exception 'made-up audit failure'; end $$"
        )
        c.execute(
            "create trigger refuse_audit before insert on ops.audit_events"
            " for each row execute function public.refuse_audit()"
        )
    db = copy.db("app_control")
    try:
        with (
            pytest.raises(psycopg.errors.RaiseException, match="made-up audit failure"),
            db.change(copy.northwind, ALICE) as tx,
        ):
            tx.execute("update tenancy.projects set name = 'Should not stay' where id = %s", [project])
            tx.audit("project.change", "project", project)
    finally:
        db.close()
        with copy.owner() as c:
            c.execute("drop trigger refuse_audit on ops.audit_events")
            c.execute("drop function public.refuse_audit()")
    assert a_project(copy, copy.northwind)[1] == name


def test_a_change_without_an_audit_entry_is_undone(copy: Copy) -> None:
    project, name = a_project(copy, copy.northwind)
    db = copy.db("app_control")
    try:
        with pytest.raises(MissingAudit), db.change(copy.northwind, ALICE) as tx:
            tx.execute("update tenancy.projects set name = 'No trace' where id = %s", [project])
    finally:
        db.close()
    assert a_project(copy, copy.northwind)[1] == name


def test_a_change_that_reads_only_needs_no_audit_entry(copy: Copy) -> None:
    db = copy.db("app_control")
    try:
        with db.change(copy.northwind, ALICE) as tx:
            assert one(tx.rows("select count(*) from tenancy.projects")) > 0
    finally:
        db.close()


# Nothing goes around this layer -----------------------------------------------------------------------------------

# The only code that may open a database connection itself. The migration step and the example data use the
# owner login on purpose: they build the database and fill a new copy, before any customer exists.
ALLOWED = {
    "services/control/src/llm_control/database.py",
    "services/control/src/llm_control/migrate.py",
    "services/control/src/llm_control/example_data.py",
}
REACHES_DATABASE = re.compile(
    r"^\s*(import (psycopg|sqlalchemy|asyncpg)|from (psycopg|sqlalchemy|asyncpg|alembic)\b)", re.M
)


def test_no_code_reaches_the_database_without_this_layer() -> None:
    sources = [p for part in ("services", "packages") for p in (ROOT / part).glob("*/src/**/*.py")]
    assert len(sources) > 20
    found = {p.relative_to(ROOT).as_posix() for p in sources if REACHES_DATABASE.search(p.read_text(encoding="utf-8"))}
    assert found - ALLOWED == set(), "only the database layer may connect to the database"
    assert "services/control/src/llm_control/database.py" in found, "the test can see an import"
