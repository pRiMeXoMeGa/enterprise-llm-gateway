"""Fixtures for tests that need a real PostgreSQL 18, Valkey 9 and the local mailbox.

See CONTRIBUTING.md for how to start them.

Without the TEST_* settings these tests are skipped, unless REQUIRE_SERVICES=1, as in GitHub Actions:
there a missing service is a failure, so a skip can never hide a problem.
"""

import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Services:
    postgres_host: str
    postgres_port: int
    owner: str
    owner_password: str = field(repr=False)
    valkey_host: str
    valkey_port: int
    valkey_password: str = field(repr=False)
    mailpit_host: str
    mailpit_smtp_port: int
    mailpit_http_port: int

    def connect(
        self, database: str = "postgres", user: str | None = None, password: str | None = None
    ) -> psycopg.Connection:
        return psycopg.connect(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=database,
            user=user or self.owner,
            password=password or self.owner_password,
            autocommit=True,
        )


@pytest.fixture(scope="session")
def services() -> Services:
    names = [
        "TEST_POSTGRES_HOST",
        "TEST_POSTGRES_PORT",
        "TEST_POSTGRES_USER",
        "TEST_POSTGRES_PASSWORD",
        "TEST_VALKEY_HOST",
        "TEST_VALKEY_PORT",
        "TEST_VALKEY_PASSWORD",
        "TEST_MAILPIT_HOST",
        "TEST_MAILPIT_SMTP_PORT",
        "TEST_MAILPIT_HTTP_PORT",
    ]
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        if os.environ.get("REQUIRE_SERVICES") == "1":
            pytest.fail(
                f"These tests need PostgreSQL, Valkey and the local mailbox, but {', '.join(missing)} is not set."
            )
        pytest.skip("PostgreSQL and Valkey are not set up for tests. See CONTRIBUTING.md.")
    e = os.environ
    return Services(
        e["TEST_POSTGRES_HOST"],
        int(e["TEST_POSTGRES_PORT"]),
        e["TEST_POSTGRES_USER"],
        e["TEST_POSTGRES_PASSWORD"],
        e["TEST_VALKEY_HOST"],
        int(e["TEST_VALKEY_PORT"]),
        e["TEST_VALKEY_PASSWORD"],
        e["TEST_MAILPIT_HOST"],
        int(e["TEST_MAILPIT_SMTP_PORT"]),
        int(e["TEST_MAILPIT_HTTP_PORT"]),
    )


@pytest.fixture
def fresh_database(services: Services) -> Iterator[str]:
    """A new, empty database for one test. It is removed afterwards."""
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def write_secret(folder: Path, name: str, value: str) -> str:
    path = folder / name
    path.write_text(value, encoding="utf-8")
    return str(path)


def migrated(services: Services, database: str, folder: Path) -> Path:
    """Brings a fresh database up to date with made-up passwords for every login. Returns their folder."""
    from llm_control.init_secrets import LOGINS
    from llm_control.migrate import migrate

    folder.mkdir(exist_ok=True)
    for i, login in enumerate(LOGINS):
        (folder / login).write_text(f"made-up-test-password-{i}", encoding="utf-8")
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=ROOT / "database" / "migrations",
        logins=folder,
    )
    return folder


def login_env(services: Services, database: str) -> dict[str, str]:
    return {
        "DATABASE_HOST": services.postgres_host,
        "DATABASE_PORT": str(services.postgres_port),
        "DATABASE_NAME": database,
    }


def control_env(folder: Path, **extra: str) -> dict[str, str]:
    """Settings for Control in a test: made-up secrets, and the UAE file with the made-up mail server added."""
    import base64

    from llm_shared.region import REGIONS_DIR
    from llm_shared.secret_store import new_key

    folder.mkdir(exist_ok=True)
    region = folder / "uae.toml"
    uae = (REGIONS_DIR / "uae.toml").read_text(encoding="utf-8")
    region.write_text(uae.replace("service_hosts = []", 'service_hosts = ["mail.example.com"]'), encoding="utf-8")
    return {
        "VALKEY_PASSWORD_FILE": write_secret(folder, "valkey_password", "made-up-x"),
        "DATABASE_PASSWORD_FILE": write_secret(folder, "app_control", "made-up-y"),
        "PLATFORM_DATABASE_PASSWORD_FILE": write_secret(folder, "app_platform", "made-up-z"),
        "SIGN_IN_DATABASE_PASSWORD_FILE": write_secret(folder, "app_sign_in", "made-up-s"),
        "SESSION_KEY_FILE": write_secret(folder, "session_key", "made-up-session-key-" + "0123456789abcdef"),
        "SECRET_STORE_KEY_FILE": write_secret(folder, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(folder / "secrets.json"),
        "REGION_FILE": str(region),
        "PUBLIC_URL": "https://uae.example.com",
        **extra,
    }
