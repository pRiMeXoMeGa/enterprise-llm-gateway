"""Tests share one Valkey. A test database that is dropped takes its organizations' published settings with it.

Left behind, they piled up by the thousand, and a Gateway copy that starts looks at every one of them before it
takes a new version, so a test of how fast it takes one failed.
"""

import uuid
from pathlib import Path

import pytest
from psycopg import sql
from redis import Redis

import conftest
from conftest import Services, forget_published, new_org, new_test_database
from llm_shared.published_settings import INDEX, release_key

pytestmark = pytest.mark.services


def test_a_dropped_test_database_leaves_no_published_settings(services: Services, database: tuple[str, Path]) -> None:
    mine, not_mine = new_org(services, database), uuid.uuid4()
    r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
    try:
        for org in (mine, not_mine):
            r.hset(INDEX, str(org), 1)
            r.set(release_key(org), "made-up version", ex=60)
        forget_published(services, database[0])
        assert not r.hexists(INDEX, str(mine)) and not r.exists(release_key(mine))
        assert r.hexists(INDEX, str(not_mine)) and r.exists(release_key(not_mine)), "only this database's own"
    finally:
        r.hdel(INDEX, str(not_mine))
        r.delete(release_key(not_mine))
        r.close()


def test_every_test_database_is_dropped_with_its_published_settings(
    services: Services, tmp_path_factory: pytest.TempPathFactory
) -> None:
    r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
    try:
        with new_test_database(services, tmp_path_factory) as made:
            org = new_org(services, made)
            r.hset(INDEX, str(org), 1)
            r.set(release_key(org), "made-up version", ex=60)
        assert not r.hexists(INDEX, str(org)) and not r.exists(release_key(org))
        with services.connect() as c:
            assert c.execute("select from pg_database where datname = %s", [made[0]]).fetchone() is None
    finally:
        r.close()


def test_a_failed_clean_up_still_drops_the_database(
    services: Services, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def valkey_is_away(services: Services, name: str) -> None:
        raise ConnectionError("made-up: Valkey is away")

    monkeypatch.setattr(conftest, "forget_published", valkey_is_away)
    with pytest.raises(ConnectionError), new_test_database(services, tmp_path_factory) as made:
        pass
    with services.connect() as c:
        assert c.execute("select from pg_database where datname = %s", [made[0]]).fetchone() is None


def test_a_database_without_tables_has_nothing_to_forget(services: Services) -> None:
    name = "test_" + uuid.uuid4().hex[:12]
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        forget_published(services, name)  # as when its migration failed before the tables were made
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))
