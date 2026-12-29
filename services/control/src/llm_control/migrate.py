"""Brings the database up to date with Alembic, then lets each part sign in with its own login.

The logins are created by the first migration without a password. Their passwords come from the secrets of
this copy, so they are set here on every run and never written into a migration.
Run with: python -m llm_control.migrate
"""

import logging
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text

from llm_control.init_secrets import LOGINS
from llm_control.settings import MigrateSettings
from llm_shared.logs import configure
from llm_shared.settings import SettingsError, load

log = logging.getLogger(__name__)


def migrate(
    *, host: str, port: int, database: str, owner: str, owner_password: str, migrations: Path, logins: Path
) -> None:
    url = URL.create(
        "postgresql+psycopg", username=owner, password=owner_password, host=host, port=port, database=database
    )
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            config = Config()
            config.set_main_option("script_location", str(migrations))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            for login in LOGINS:
                password = (logins / login).read_text(encoding="utf-8").strip()
                # ALTER ROLE takes no parameters, so the password is quoted by the database itself.
                quoted = connection.execute(text("select quote_literal(:p)"), {"p": password}).scalar_one()
                # login comes from the fixed LOGINS list in the code, never from outside.
                connection.exec_driver_sql(f'alter role "{login}" with login password {quoted}')
    finally:
        engine.dispose()


def main() -> None:
    try:
        s = load(MigrateSettings, os.environ)
    except SettingsError as e:
        print(f"migrate: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    configure("migrate", s.log_level)
    migrate(
        host=s.database_host,
        port=s.database_port,
        database=s.database_name,
        owner=s.database_owner,
        owner_password=s.database_owner_password.get_secret_value(),
        migrations=s.migrations_dir,
        logins=s.logins_dir,
    )
    log.info("The database is up to date, and every part has its own login")


if __name__ == "__main__":
    main()
