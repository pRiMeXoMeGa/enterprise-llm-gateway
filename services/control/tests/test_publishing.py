"""Step 1.17: Control checks all settings of an organization together, then publishes a numbered, signed version.

Done when: a change in the website reaches both Gateway copies within 5 seconds. This file checks Control's half:
a change is published within seconds, signed so that the Gateway accepts it, and holds no secret.
"""

import asyncio
import time
import uuid
from typing import Any

import pytest
from redis.asyncio import Redis

from conftest import (
    REGION,
    SIGNING_KEY,
    SIGNING_PUBLIC_KEY,
    Client,
    Lab,
    OpenAIStandIn,
    Services,
    new_org,
    owner_row,
    signed_in_member,
)
from llm_shared.published_settings import INDEX, Release, Verifier, release_key

pytestmark = pytest.mark.services


def versions(lab: Lab) -> list[dict[str, Any]]:
    r = lab.admin.get(lab.path + "/settings-releases")
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = r.json()["items"]
    return found


def newest(lab: Lab, after: int = 0, seconds: float = 5) -> dict[str, Any]:
    """The newest version, once it is newer than `after`."""
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        found = versions(lab)
        if found and found[0]["version"] > after:
            return found[0]
        time.sleep(0.1)
    raise AssertionError(f"No version after {after} within {seconds} seconds")


def in_valkey(services: Services, org: uuid.UUID) -> Release:
    async def read() -> tuple[bytes | str | None, bytes | str | None]:
        r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
        try:
            return await r.get(release_key(org)), await r.hget(INDEX, str(org))
        finally:
            await r.aclose()

    text, listed = asyncio.run(read())
    assert text is not None and listed is not None
    release = Verifier([SIGNING_PUBLIC_KEY]).verify(text, org)
    assert release.version == int(listed)
    return release


def test_a_change_is_published_within_seconds_signed_for_the_gateway(lab: Lab, services: Services) -> None:
    first = newest(lab)
    started = time.monotonic()
    made = lab.admin.post(lab.path + "/projects", json={"name": "Search", "owner_id": str(lab.admin_id)})
    assert made.status_code == 201, made.text
    second = newest(lab, first["version"])
    assert time.monotonic() - started < 5
    assert second["version"] == first["version"] + 1
    assert [p["name"] for p in second["snapshot"]["projects"]] == ["Search"]
    release = in_valkey(services, lab.id)  # the Gateway's own check passes
    assert release.version == second["version"] and release.key_name == second["signing_key_name"]
    (audited,) = owner_row(
        services,
        lab.database,
        "select count(*) from ops.audit_events where organization_id = %s and action = 'settings.publish'"
        " and resource_id = %s",
        [lab.id, str(second["version"])],
    )
    assert audited == 1  # every version leaves its audit entry


def test_nothing_new_is_published_when_the_settings_did_not_change(lab: Lab, control: Client) -> None:
    first = newest(lab)
    publisher = control().app.state.publisher  # type: ignore[attr-defined]
    again = publisher.in_database(lab.id)
    assert again is not None and again.version == first["version"]
    lab.admin.patch(lab.path, json={"default_language": "en"})  # a change of nothing the Gateway uses
    time.sleep(1)
    assert versions(lab)[0]["version"] == first["version"]


def test_a_version_holds_the_address_of_a_secret_never_the_secret(
    openai: OpenAIStandIn, lab: Lab, services: Services
) -> None:
    secret = "sk-made-up-" + uuid.uuid4().hex
    openai.keys.add(secret)
    first = newest(lab)
    # One of our own servers that needs a key: active once a call with the key works.
    account = lab.account(
        connection_type="openai_compatible",
        sign_in_method="api_key",
        plain_http=False,
        endpoint_host=openai.host,
        secret=secret,
    )
    assert account["status"] == "active"
    shown = newest(lab, first["version"])
    accounts = shown["snapshot"]["accounts"]
    assert all("vault_ref" not in a for a in accounts)  # not even the address is shown to people
    (saved,) = owner_row(
        services,
        lab.database,
        "select snapshot::text from ops.settings_releases where organization_id = %s order by version desc limit 1",
        [lab.id],
    )
    assert secret not in saved
    assert secret not in str(in_valkey(services, lab.id).snapshot)


def test_a_suspended_company_is_published_with_nothing_but_its_status(lab: Lab) -> None:
    lab.admin.post(lab.path + "/projects", json={"name": "Search", "owner_id": str(lab.admin_id)})
    before = newest(lab)
    r = lab.owner.post(REGION + f"/organizations/{lab.id}/suspend", json={"reason": "Unpaid for three months"})
    assert r.status_code == 200, r.text
    after = lab.owner.get(lab.path + "/settings-releases")
    assert after.status_code == 200, after.text
    started = time.monotonic()
    while after.json()["items"][0]["version"] == before["version"] and time.monotonic() - started < 5:
        time.sleep(0.1)
        after = lab.owner.get(lab.path + "/settings-releases")
    assert after.json()["items"][0]["snapshot"] == {"organization": {"status": "suspended"}}


def test_broken_settings_are_not_published_and_raise_one_alert(lab: Lab, control: Client, services: Services) -> None:
    first = newest(lab)
    publisher = control().app.state.publisher  # type: ignore[attr-defined]
    good_build = publisher._build

    def broken(tx: Any) -> dict[str, Any]:
        snapshot: dict[str, Any] = good_build(tx)
        snapshot["accounts"].append({"id": "x", "api_key": "made-up"})
        return snapshot

    publisher._build = broken
    try:
        for _ in range(2):
            kept = publisher.in_database(lab.id)
            assert kept is not None and kept.version == first["version"]  # the last good version stays
    finally:
        publisher._build = good_build
    (alerts,) = owner_row(
        services,
        lab.database,
        "select count(*) from ops.alerts where organization_id = %s and title = 'The settings could not be published'",
        [lab.id],
    )
    assert alerts == 1
    assert versions(lab)[0]["version"] == first["version"]


def test_versions_and_gateway_copies_need_the_right_to_read_settings(
    lab: Lab, control: Client, services: Services
) -> None:
    newest(lab)
    analyst, _ = signed_in_member(control, services, lab.database, lab.id, "analyst")
    for path in ("/settings-releases", "/settings-releases/1", "/gateway-instances"):
        assert analyst.get(lab.path + path).status_code == 403, path
    auditor, _ = signed_in_member(control, services, lab.database, lab.id, "auditor")
    assert auditor.get(lab.path + "/settings-releases/1").status_code == 200
    assert auditor.get(lab.path + "/gateway-instances").status_code == 200


def test_one_version_is_shown_and_an_unknown_one_is_not_found(lab: Lab) -> None:
    shown = newest(lab)
    got = lab.admin.get(lab.path + f"/settings-releases/{shown['version']}")
    assert got.status_code == 200 and got.json()["version"] == shown["version"]
    assert "signature" not in got.json() and "checksum" not in got.json()
    assert lab.admin.get(lab.path + "/settings-releases/999999").status_code == 404
    assert lab.admin.get(lab.path + "/settings-releases/0").status_code == 422


def test_versions_are_numbered_per_company(lab: Lab, services: Services, database: tuple[str, Any]) -> None:
    other = new_org(services, database)
    newest(lab)
    started = time.monotonic()
    while time.monotonic() - started < 40:  # the round every 30 seconds publishes a company nobody changed
        found = owner_row(
            services, database, "select count(*) from ops.settings_releases where organization_id = %s", [other]
        )
        if found[0]:
            break
        time.sleep(0.5)
    (first,) = owner_row(
        services, database, "select min(version) from ops.settings_releases where organization_id = %s", [other]
    )
    assert first == 1


def test_only_names_that_hold_a_secret_stop_a_version() -> None:
    from llm_control.publisher import check

    def snapshot(**extra: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "organization": {"status": "active"},
            "models": [],
            "accounts": [],
            "deployments": [],
            "projects": [],
            "teams": [],
            "prices": [],
            "budgets": [{"id": "b", "api_key_id": None, "user_id": None}],
        }
        return {**base, **extra}

    assert check(snapshot()) == []  # a budget for one key names the key, it does not hold it
    for name in ("api_key", "secret", "password", "private_key", "client_secret", "db_password"):
        assert check(snapshot(accounts=[{"id": "a", name: "x"}])), name


def test_a_new_company_with_its_budget_is_published_without_an_alert(lab: Lab, services: Services) -> None:
    newest(lab)
    (alerts,) = owner_row(
        services, lab.database, "select count(*) from ops.alerts where organization_id = %s", [lab.id]
    )
    assert alerts == 0


def etag_change(lab: Lab, path: str, **changes: Any) -> Any:
    etag = lab.admin.get(lab.path + path).headers["etag"]
    r = lab.admin.patch(lab.path + path, json=changes, headers={"If-Match": etag})
    assert r.status_code == 200, r.text
    return r


def test_a_switched_off_account_leaves_the_gateway_with_its_models(lab: Lab, services: Services) -> None:
    lab.allow("test-chat")
    account = lab.account()
    made = lab.deploy(account)
    assert made.status_code == 201, made.text
    # Usable for a project: as an approved preview would be.
    owner_row(
        services,
        lab.database,
        "update gateway.deployments set status = 'preview' where id = %s returning id",
        [made.json()["id"]],
    )
    before = newest(lab)
    lab.admin.post(lab.path + "/projects", json={"name": "Nudge", "owner_id": str(lab.admin_id)})
    with_it = newest(lab, before["version"])
    assert [d["id"] for d in with_it["snapshot"]["deployments"]] == [made.json()["id"]]
    etag_change(lab, f"/accounts/{account['id']}", status="disabled")
    without = newest(lab, with_it["version"])
    assert without["snapshot"]["accounts"] == [] and without["snapshot"]["deployments"] == []


def test_an_archived_project_leaves_the_gateway_with_its_teams(lab: Lab) -> None:
    project = lab.admin.post(lab.path + "/projects", json={"name": "Search", "owner_id": str(lab.admin_id)}).json()
    team = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Blue"})
    assert team.status_code == 201, team.text
    with_it = newest(lab)
    started = time.monotonic()
    while not with_it["snapshot"]["teams"] and time.monotonic() - started < 5:
        time.sleep(0.1)
        with_it = newest(lab)
    assert [t["name"] for t in with_it["snapshot"]["teams"]] == ["Blue"]
    etag_change(lab, f"/projects/{project['id']}", status="archived")
    without = newest(lab, with_it["version"])
    assert without["snapshot"]["projects"] == [] and without["snapshot"]["teams"] == []


def test_the_alert_is_closed_once_settings_are_published_again(lab: Lab, control: Client, services: Services) -> None:
    newest(lab)
    publisher = control().app.state.publisher  # type: ignore[attr-defined]
    good_build = publisher._build

    def broken(tx: Any) -> dict[str, Any]:
        snapshot: dict[str, Any] = good_build(tx)
        snapshot["accounts"].append({"id": "x", "api_key": "made-up"})
        return snapshot

    publisher._build = broken
    try:
        publisher.in_database(lab.id)
    finally:
        publisher._build = good_build
    lab.admin.post(lab.path + "/projects", json={"name": "Fixed", "owner_id": str(lab.admin_id)})
    publisher.in_database(lab.id)
    (open_alerts,) = owner_row(
        services,
        lab.database,
        "select count(*) from ops.alerts where organization_id = %s and title = 'The settings could not be published'"
        " and closed_at is null",
        [lab.id],
    )
    assert open_alerts == 0


def test_an_older_version_never_replaces_a_newer_one_in_valkey(services: Services) -> None:
    from llm_control.publisher import Publisher
    from llm_shared.published_settings import Signer

    org, signer = uuid.uuid4(), Signer(SIGNING_KEY)

    async def run() -> tuple[bytes | str | None, bytes | str | None]:
        r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
        publisher = Publisher(None, None, r, signer)  # type: ignore[arg-type]
        try:
            await publisher.put(signer.sign(org, 6, {"organization": {"status": "active"}}))
            await publisher.put(signer.sign(org, 5, {"organization": {"status": "active"}}))  # a slower copy
            return await r.hget(INDEX, str(org)), await r.get(release_key(org))
        finally:
            await r.hdel(INDEX, str(org))
            await r.delete(release_key(org))
            await r.aclose()

    listed, text = asyncio.run(run())
    assert listed is not None and int(listed) == 6
    assert text is not None and Verifier([SIGNING_PUBLIC_KEY]).verify(text, org).version == 6


def test_a_model_is_published_with_what_the_gateway_checks_a_request_against(lab: Lab) -> None:
    lab.allow("test-chat")
    before = newest(lab)
    lab.admin.post(lab.path + "/projects", json={"name": "Nudge", "owner_id": str(lab.admin_id)})
    (chat,) = [m for m in newest(lab, before["version"])["snapshot"]["models"] if m["name"] == "test-chat"]
    # The abilities of the catalog file, with the reasoning levels and streaming the Gateway needs from step 1.19.
    assert {k: chat[k] for k in ("context_tokens", "max_output_tokens", "input_media", "supports_tools")} == {
        "context_tokens": 32000,
        "max_output_tokens": 4000,
        "input_media": ["text"],
        "supports_tools": False,
    }
    assert chat["reasoning_levels"] == [] and chat["supports_streaming"] is True
