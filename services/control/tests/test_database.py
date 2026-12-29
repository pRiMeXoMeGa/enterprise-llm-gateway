"""Database changes go through Alembic, the first change is schema.sql, and each part signs in with its own login."""

from pathlib import Path

import psycopg
import pytest

from conftest import ROOT, Services
from llm_control.init_secrets import LOGINS
from llm_control.migrate import migrate

pytestmark = pytest.mark.services
MIGRATIONS = ROOT / "database" / "migrations"
SCHEMAS = "('identity','tenancy','catalog','gateway','usage','ops')"

# Everything that makes up the design: columns, rules, indexes, functions, triggers, policies, grants and starting data.
DESCRIBE = [
    f"""select table_schema, table_name, column_name, data_type, udt_name, is_nullable, column_default
        from information_schema.columns where table_schema in {SCHEMAS}""",
    f"""select n.nspname, c.relname, k.conname, pg_get_constraintdef(k.oid) from pg_constraint k
        join pg_class c on c.oid = k.conrelid join pg_namespace n on n.oid = c.relnamespace
        where n.nspname in {SCHEMAS}""",
    f"select schemaname, tablename, indexname, indexdef from pg_indexes where schemaname in {SCHEMAS}",
    f"""select n.nspname, p.proname, pg_get_functiondef(p.oid), p.proacl::text from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace where n.nspname in {SCHEMAS}""",
    f"""select n.nspname, c.relname, t.tgname, pg_get_triggerdef(t.oid) from pg_trigger t
        join pg_class c on c.oid = t.tgrelid
        join pg_namespace n on n.oid = c.relnamespace where not t.tgisinternal and n.nspname in {SCHEMAS}""",
    f"""select schemaname, tablename, policyname, permissive, roles::text, cmd, qual, with_check from pg_policies
        where schemaname in {SCHEMAS}""",
    f"""select n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity, c.relacl::text from pg_class c
        join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r','v','S') and n.nspname in {SCHEMAS}""",
    f"""select table_schema, table_name, column_name, grantee, privilege_type from information_schema.column_privileges
        where table_schema in {SCHEMAS} and grantee like 'app\\_%'""",
    "select code, name, traffic_scope, assignable_to from tenancy.roles",
    "select role_code, permission from tenancy.role_permissions",
]


def describe(connection: psycopg.Connection) -> list[list[tuple[object, ...]]]:
    return [sorted(connection.execute(q.encode()).fetchall(), key=repr) for q in DESCRIBE]


def passwords(tmp_path: Path) -> Path:
    for i, login in enumerate(LOGINS):
        (tmp_path / login).write_text(f"made-up-test-password-{i}", encoding="utf-8")
    return tmp_path


def run(services: Services, database: str, logins: Path) -> None:
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=MIGRATIONS,
        logins=logins,
    )


def test_the_migrations_build_exactly_schema_sql(services: Services, tmp_path: Path, fresh_database: str) -> None:
    run(services, fresh_database, passwords(tmp_path))
    with services.connect(fresh_database) as migrated:
        built = describe(migrated)
    with services.connect() as c:
        c.execute("create database test_from_schema_sql")
    try:
        with services.connect("test_from_schema_sql") as direct:
            direct.execute((ROOT / "database" / "schema.sql").read_text(encoding="utf-8").encode())
            expected = describe(direct)
    finally:
        with services.connect() as c:
            c.execute("drop database test_from_schema_sql with (force)")
    assert built == expected, "schema.sql has changed without a new migration in database/migrations"


def test_a_second_run_changes_nothing(services: Services, tmp_path: Path, fresh_database: str) -> None:
    logins = passwords(tmp_path)
    run(services, fresh_database, logins)
    with services.connect(fresh_database) as c:
        before = describe(c)
    run(services, fresh_database, logins)
    with services.connect(fresh_database) as c:
        assert describe(c) == before


def test_each_part_signs_in_with_its_own_login(services: Services, tmp_path: Path, fresh_database: str) -> None:
    logins = passwords(tmp_path)
    run(services, fresh_database, logins)
    for login in LOGINS:
        with services.connect(fresh_database, login, (logins / login).read_text(encoding="utf-8")) as c:
            assert c.execute("select current_user").fetchone() == (login,)


def test_a_login_can_do_only_what_schema_sql_allows(services: Services, tmp_path: Path, fresh_database: str) -> None:
    logins = passwords(tmp_path)
    run(services, fresh_database, logins)
    with services.connect(fresh_database, "app_control", (logins / "app_control").read_text(encoding="utf-8")) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from identity.password_logins")
        assert c.execute("select count(*) from tenancy.projects").fetchone() == (0,)


def test_a_wrong_password_is_refused(services: Services, tmp_path: Path, fresh_database: str) -> None:
    run(services, fresh_database, passwords(tmp_path))
    with pytest.raises(psycopg.OperationalError):
        services.connect(fresh_database, "app_worker", "not-the-password")
