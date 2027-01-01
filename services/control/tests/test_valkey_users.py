"""Step 1.17: each part reaches Valkey as its own user, with only the keys and commands it needs.

The rules are the ones the first start writes into valkey.conf. They are given to the test Valkey for the
length of each test, then the users are removed again.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import NoPermissionError, ResponseError

from conftest import SIGNING_KEY, SIGNING_PUBLIC_KEY, Services
from llm_control.init_secrets import create_secrets
from llm_control.publisher import Publisher
from llm_control.worker.instances import reports
from llm_gateway.published import PublishedSettings
from llm_shared.published_settings import INDEX, Signer, Verifier, instance_key, release_key

PARTS = ("gateway", "control", "worker", "health")


def rules(tmp_path: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    """The users of a new copy's valkey.conf, and each part's password."""
    create_secrets(tmp_path)
    users = {}
    for line in (tmp_path / "valkey" / "valkey.conf").read_text(encoding="utf-8").splitlines():
        if line.startswith("user ") and line.split()[1] in PARTS:
            users[line.split()[1]] = line.split()[2:]
    folders = {"gateway": "gateway", "control": "control", "worker": "worker", "health": "valkey"}
    passwords = {
        p: (tmp_path / folders[p] / ("health_password" if p == "health" else "valkey_password")).read_text(
            encoding="utf-8"
        )
        for p in PARTS
    }
    return users, passwords


Run = Callable[[Callable[[dict[str, Redis]], Awaitable[Any]]], Any]


@pytest.fixture
def as_parts(services: Services, tmp_path: Path) -> Run:
    users, passwords = rules(tmp_path)
    assert set(users) == set(PARTS)

    def run(test: Callable[[dict[str, Redis]], Awaitable[Any]]) -> Any:
        async def inside() -> Any:
            admin = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
            try:
                for name, rule in users.items():
                    # The rules as valkey.conf holds them, which the typed acl_setuser cannot take as they are.
                    await admin.execute_command("ACL", "SETUSER", name, "reset", *rule)  # type: ignore[no-untyped-call]
                async with connected(services, passwords) as parts:
                    return await test(parts)
            finally:
                await admin.acl_deluser(*PARTS)
                await admin.aclose()

        return asyncio.run(inside())

    return run


@asynccontextmanager
async def connected(services: Services, passwords: dict[str, str]) -> AsyncIterator[dict[str, Redis]]:
    parts = {
        p: Redis(host=services.valkey_host, port=services.valkey_port, username=p, password=passwords[p]) for p in PARTS
    }
    try:
        yield parts
    finally:
        for r in parts.values():
            await r.aclose()


async def refused(command: Awaitable[Any]) -> bool:
    try:
        await command
    except (NoPermissionError, ResponseError) as e:
        return "permission" in str(e).lower() or "noperm" in str(e).lower()
    return False


def test_the_gateway_reads_settings_and_reports_but_cannot_change_them(as_parts: Run) -> None:
    async def test(p: dict[str, Redis]) -> None:
        gateway = p["gateway"]
        org = uuid.uuid4()
        assert await gateway.ping()
        assert await gateway.get(release_key(org)) is None
        assert await gateway.hgetall(INDEX) is not None
        assert await gateway.set(instance_key("gateway-x"), "{}", ex=5)
        assert await refused(gateway.set(release_key(org), "forged"))  # a version only Control may write
        assert await refused(gateway.hset(INDEX, str(org), 99))
        assert await refused(gateway.publish("settings:published", f"{org}:99"))
        assert await refused(gateway.get("sign-in:anything"))  # Control's keys
        assert await refused(gateway.flushall())
        assert await refused(gateway.config_get("*"))
        await p["control"].delete(instance_key("gateway-x"))

    as_parts(test)


def test_the_worker_reads_the_reports_only(as_parts: Run) -> None:
    async def test(p: dict[str, Redis]) -> None:
        worker = p["worker"]
        assert await worker.get(instance_key("gateway-x")) is None
        await p["gateway"].set(instance_key("gateway-x"), "{}", ex=5)
        found = [k async for k in worker.scan_iter(match="gateway:instance:*", count=10)]
        assert instance_key("gateway-x").encode() in found
        assert await refused(worker.set(instance_key("gateway-x"), "{}"))
        assert await refused(worker.get(release_key(uuid.uuid4())))
        assert await refused(worker.publish("settings:published", "x"))
        await p["control"].delete(instance_key("gateway-x"))

    as_parts(test)


def test_control_may_do_its_work_but_not_run_valkey(as_parts: Run) -> None:
    async def test(p: dict[str, Redis]) -> None:
        control = p["control"]
        assert await control.set("sign-in:made-up", "x", ex=5)
        assert await control.delete("sign-in:made-up") == 1
        assert await refused(control.flushall())
        assert await refused(control.config_set("appendonly", "no"))
        assert await refused(control.acl_list())
        assert await refused(control.keys("*"))

    as_parts(test)


def test_the_health_check_may_only_ping(as_parts: Run) -> None:
    async def test(p: dict[str, Redis]) -> None:
        assert await p["health"].ping()
        assert await refused(p["health"].get(instance_key("gateway-x")))

    as_parts(test)


def test_each_part_can_do_what_its_code_does_as_its_own_user(as_parts: Run, tmp_path: Path) -> None:
    """Publishing, taking a version, reporting and reading the reports, each with its part's own user."""
    org, signer = uuid.uuid4(), Signer(SIGNING_KEY)
    name = "gateway-" + uuid.uuid4().hex[:8]

    async def test(p: dict[str, Redis]) -> None:
        publisher = Publisher(None, None, p["control"], signer)  # type: ignore[arg-type]
        await publisher.put(signer.sign(org, 3, {"organization": {"status": "active"}}))
        published = PublishedSettings(Verifier([SIGNING_PUBLIC_KEY]), tmp_path / "settings", name)
        await published.look(p["gateway"])
        assert published.versions()[org] == 3  # the test Valkey also holds the versions of other tests
        await published.report(p["gateway"])
        assert name in await reports(p["worker"])
        listener = p["gateway"].pubsub()
        await listener.subscribe("settings:published")
        await listener.aclose()
        for key in (release_key(org), instance_key(name)):
            await p["control"].delete(key)
        await p["control"].hdel(INDEX, str(org))

    as_parts(test)
