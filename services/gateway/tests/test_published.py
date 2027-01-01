"""The Gateway takes published settings only when they are well signed, and keeps working without Valkey."""

import asyncio
import base64
import json
import socket
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from conftest import Services, write_secret
from llm_gateway.app import create_app
from llm_gateway.published import PublishedSettings
from llm_gateway.settings import GatewaySettings
from llm_shared.published_settings import (
    CHANNEL,
    INDEX,
    Signer,
    Verifier,
    instance_key,
    new_key_pair,
    release_key,
    to_text,
)
from llm_shared.secret_store import new_key
from llm_shared.settings import load

PRIVATE, PUBLIC = new_key_pair()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def store(tmp_path: Path) -> dict[str, str]:
    return {
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
    }


SIGNER = Signer(PRIVATE)


def holder(folder: Path, name: str = "gateway-test") -> PublishedSettings:
    return PublishedSettings(Verifier([PUBLIC]), folder, name)


def signed(org: uuid.UUID, version: int, **snapshot: Any) -> str:
    return to_text(SIGNER.sign(org, version, {"status": "active", **snapshot}))


def test_a_well_signed_version_is_used_and_saved_on_disk(tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path)
    assert settings.offer(org, signed(org, 1, projects=["Search"]))
    release = settings.get(org)
    assert release is not None and release.version == 1 and release.snapshot["projects"] == ["Search"]
    assert (tmp_path / f"{org}.json").is_file()


def test_a_wrong_signature_keeps_the_old_version_and_is_reported(tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path)
    settings.offer(org, signed(org, 1, projects=["Search"]))
    forged = json.loads(signed(org, 2, projects=["Search", "Stolen"]))
    forged["snapshot"]["projects"] = ["Stolen"]
    assert not settings.offer(org, json.dumps(forged), 2)
    release = settings.get(org)
    assert release is not None and release.version == 1 and release.snapshot["projects"] == ["Search"]
    assert settings.refused[org].version == 2 and "checksum" in settings.refused[org].reason
    assert json.loads((tmp_path / f"{org}.json").read_text())["version"] == 1  # the disk copy is not changed


def test_a_broken_version_keeps_the_old_one(tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path)
    settings.offer(org, signed(org, 1))
    assert not settings.offer(org, "{not json", 2)
    release = settings.get(org)
    assert release is not None and release.version == 1 and org in settings.refused


def test_a_version_signed_by_another_key_is_never_used(tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path)
    stranger = Signer(new_key_pair()[0])
    assert not settings.offer(org, to_text(stranger.sign(org, 1, {"status": "active"})), 1)
    assert settings.get(org) is None


def test_an_older_version_never_replaces_a_newer_one(tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path)
    settings.offer(org, signed(org, 5))
    assert not settings.offer(org, signed(org, 4))
    release = settings.get(org)
    assert release is not None and release.version == 5 and org not in settings.refused


def test_after_a_restart_the_copy_on_disk_is_used(tmp_path: Path) -> None:
    org = uuid.uuid4()
    holder(tmp_path).offer(org, signed(org, 3, projects=["Search"]))
    again = holder(tmp_path)
    assert again.load_from_disk() == 1
    release = again.get(org)
    assert release is not None and release.version == 3


def test_a_damaged_copy_on_disk_is_left_out_and_reported(tmp_path: Path) -> None:
    good, bad = uuid.uuid4(), uuid.uuid4()
    settings = holder(tmp_path)
    settings.offer(good, signed(good, 1))
    settings.offer(bad, signed(bad, 1))
    text = (tmp_path / f"{bad}.json").read_text().replace('"active"', '"suspended"')
    (tmp_path / f"{bad}.json").write_text(text)
    again = holder(tmp_path)
    assert again.load_from_disk() == 1
    assert again.get(good) is not None and again.get(bad) is None and bad in again.refused


def test_a_copy_on_disk_cannot_be_moved_to_another_company(tmp_path: Path) -> None:
    org, other = uuid.uuid4(), uuid.uuid4()
    holder(tmp_path).offer(org, signed(org, 1))
    (tmp_path / f"{org}.json").rename(tmp_path / f"{other}.json")
    again = holder(tmp_path)
    assert again.load_from_disk() == 0 and again.get(other) is None


def gateway_settings(tmp_path: Path, valkey: dict[str, str]) -> GatewaySettings:
    return load(
        GatewaySettings,
        {
            **valkey,
            **store(tmp_path),
            "SETTINGS_PUBLIC_KEY_FILE": write_secret(tmp_path, "settings_public_key", PUBLIC),
            "SETTINGS_FOLDER": str(tmp_path / "settings"),
            "GATEWAY_NAME": "gateway-test",
        },
    )


def test_with_control_database_and_valkey_stopped_a_restarted_gateway_still_has_its_settings(tmp_path: Path) -> None:
    org = uuid.uuid4()
    holder(tmp_path / "settings").offer(org, signed(org, 4, projects=["Search"]))
    nothing_there = {
        "VALKEY_HOST": "127.0.0.1",
        "VALKEY_PORT": str(free_port()),
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", "made-up"),
    }
    # The Gateway has no database or Control address at all, so only Valkey needs to be away.
    with TestClient(create_app(gateway_settings(tmp_path, nothing_there))) as client:
        in_use: PublishedSettings = client.app.state.published  # type: ignore[attr-defined]
        release = in_use.get(org)
        assert release is not None and release.version == 4 and release.snapshot["projects"] == ["Search"]
        assert client.get("/health/live").status_code == 200


def valkey_env(services: Services, tmp_path: Path) -> dict[str, str]:
    return {
        "VALKEY_HOST": services.valkey_host,
        "VALKEY_PORT": str(services.valkey_port),
        "VALKEY_USER": "default",
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", services.valkey_password),
    }


def redis(services: Services) -> Redis:
    return Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)


async def publish(r: Redis, org: uuid.UUID, version: int, text: str) -> None:
    await r.set(release_key(org), text)
    await r.hset(INDEX, str(org), version)
    await r.publish(CHANNEL, f"{org}:{version}")


@pytest.mark.services
def test_a_new_version_in_valkey_is_taken_at_once_and_reported(services: Services, tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path, "gateway-" + uuid.uuid4().hex[:8])

    async def run() -> tuple[float, dict[str, Any]]:
        r = redis(services)
        following = asyncio.create_task(settings.follow(r, every=30))  # far longer than the test may take
        try:
            await asyncio.sleep(0.5)
            started = time.monotonic()
            await publish(r, org, 1, signed(org, 1, projects=["Search"]))
            while settings.get(org) is None and time.monotonic() - started < 5:
                await asyncio.sleep(0.02)
            took = time.monotonic() - started
            await asyncio.sleep(0.2)
            report = json.loads(await r.get(instance_key(settings.name)) or "{}")
        finally:
            following.cancel()
            await r.hdel(INDEX, str(org))
            await r.aclose()
        return took, report

    took, report = asyncio.run(run())
    assert took < 2, "the channel tells the copy at once; it does not wait for the next look"
    assert report["versions"][str(org)] == 1


@pytest.mark.services
def test_a_refused_version_in_valkey_is_reported_for_an_alert(services: Services, tmp_path: Path) -> None:
    org, settings = uuid.uuid4(), holder(tmp_path, "gateway-" + uuid.uuid4().hex[:8])

    async def run() -> dict[str, Any]:
        r = redis(services)
        try:
            await publish(r, org, 1, signed(org, 1))
            await settings.look(r)
            await publish(r, org, 2, to_text(Signer(new_key_pair()[0]).sign(org, 2, {"status": "active"})))
            await settings.look(r)
            found: dict[str, Any] = json.loads(await r.get(instance_key(settings.name)) or "{}")
            return found
        finally:
            await r.hdel(INDEX, str(org))
            await r.aclose()

    report = asyncio.run(run())
    assert report["versions"][str(org)] == 1
    assert report["refused"][str(org)]["version"] == 2 and "key" in report["refused"][str(org)]["reason"]


@pytest.mark.services
def test_the_gateway_takes_the_published_settings_when_it_starts(services: Services, tmp_path: Path) -> None:
    org = uuid.uuid4()

    async def put() -> None:
        r = redis(services)
        await publish(r, org, 2, signed(org, 2))
        await r.aclose()

    asyncio.run(put())
    try:
        with TestClient(create_app(gateway_settings(tmp_path, valkey_env(services, tmp_path)))) as client:
            in_use: PublishedSettings = client.app.state.published  # type: ignore[attr-defined]
            started = time.monotonic()
            while in_use.get(org) is None and time.monotonic() - started < 5:
                time.sleep(0.05)
            release = in_use.get(org)
            assert release is not None and release.version == 2
    finally:

        async def remove() -> None:
            r = redis(services)
            await r.hdel(INDEX, str(org))
            await r.aclose()

        asyncio.run(remove())
