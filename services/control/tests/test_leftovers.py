"""Tests share one Valkey. A test database that is dropped takes its organizations' published settings with it.

Left behind, they piled up by the thousand, and a Gateway copy that starts looks at every one of them before it
takes a new version, so a test of how fast it takes one failed.
"""

import uuid
from pathlib import Path

import pytest
from redis import Redis

from conftest import Services, forget_published, new_org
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
