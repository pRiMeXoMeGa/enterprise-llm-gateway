"""Step 1.18: API keys. Shown once, kept as a fingerprint, managed by the right people, and published so the
Gateway knows at once when a key, its owner or its project stops."""

import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import Lab, owner_row, project_member

pytestmark = pytest.mark.services


def newest(lab: Lab, after: int = 0, seconds: float = 5) -> dict[str, Any]:
    """The newest published version, once it is newer than `after`."""
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        r = lab.admin.get(lab.path + "/settings-releases")
        assert r.status_code == 200, r.text
        found: list[dict[str, Any]] = r.json()["items"]
        if found and found[0]["version"] > after:
            return found[0]
        time.sleep(0.1)
    raise AssertionError(f"No version after {after} within {seconds} seconds")


def soon(days: int = 30) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def setup(lab: Lab) -> tuple[dict[str, Any], str]:
    """A project that may use the test model, which a connected model serves."""
    lab.allow("test-chat")
    account = lab.account()
    made = lab.deploy(account)
    assert made.status_code == 201, made.text
    owner_row(
        lab.services,
        lab.database,
        "update gateway.deployments set status = 'preview' where id = %s returning id",
        [made.json()["id"]],
    )
    project = lab.admin.post(lab.path + "/projects", json={"name": "Invoices", "owner_id": str(lab.admin_id)}).json()
    model = lab.model("test-chat")["id"]
    allowed = lab.admin.post(lab.path + f"/projects/{project['id']}/models", json={"model_id": model})
    assert allowed.status_code == 201, allowed.text
    return project, model


def create(client: TestClient, lab: Lab, project: dict[str, Any], **fields: Any) -> Any:
    body = {"project_id": project["id"], "name": "Billing job", "expires_at": soon(), **fields}
    return client.post(lab.path + "/api-keys", json=body)


def published_keys(lab: Lab, after: int = 0) -> tuple[int, list[dict[str, Any]]]:
    found = newest(lab, after)
    return found["version"], found["snapshot"].get("api_keys", [])


def wait_for_keys(lab: Lab, test: Any, after: int = 0, seconds: float = 10) -> list[dict[str, Any]]:
    started = time.monotonic()
    while True:
        version, keys = published_keys(lab)
        if version > after and test(keys):
            return keys
        assert time.monotonic() - started < seconds, keys
        time.sleep(0.2)


def test_a_key_is_shown_once_and_published_only_as_its_fingerprint(lab: Lab) -> None:
    project, model = setup(lab)
    r = create(lab.admin, lab, project, model_ids=[model], allowed_ips=["10.1.2.3", "192.168.0.0/16"])
    assert r.status_code == 201, r.text
    key, record = r.json()["key"], r.json()["record"]
    assert key.startswith("gw_uae_") and len(key) == len("gw_uae_") + 43
    assert record["key_prefix"] == key[:11] and record["last_four"] == key[-4:]
    assert record["user_id"] == lab.admin_id and record["model_ids"] == [model]
    assert record["allowed_ips"] == ["10.1.2.3/32", "192.168.0.0/16"]
    listed = lab.admin.get(lab.path + "/api-keys").json()["items"]
    assert [k["id"] for k in listed] == [record["id"]]
    assert key not in str(listed)
    keys = wait_for_keys(lab, lambda ks: any(k["id"] == record["id"] for k in ks))
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    assert [k["fingerprint"] for k in keys] == [fingerprint]
    # Never the key itself, in the version or in the audit log.
    (in_log,) = owner_row(
        lab.services,
        lab.database,
        "select count(*) from ops.audit_events where organization_id = %s and (before_value::text like %s"
        " or after_value::text like %s)",
        [lab.id, f"%{key[7:]}%", f"%{key[7:]}%"],
    )
    assert in_log == 0
    assert key not in str(newest(lab))


def test_a_key_needs_a_model_of_its_project_a_real_address_and_an_end_within_a_year(lab: Lab) -> None:
    project, _ = setup(lab)
    other = lab.add_to_catalog("made-up-other-" + uuid.uuid4().hex[:6])
    cases: list[tuple[dict[str, Any], str]] = [
        ({"model_ids": [other["id"]]}, "model_ids"),
        ({"allowed_ips": ["not-an-address"]}, "allowed_ips"),
        ({"expires_at": soon(400)}, "expires_at"),
        ({"expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()}, "expires_at"),
        ({"team_id": str(uuid.uuid4())}, "team_id"),
        ({"service_account_id": str(uuid.uuid4())}, "service_account_id"),
    ]
    for fields, param in cases:
        r = create(lab.admin, lab, project, **fields)
        assert r.status_code == 422, (fields, r.text)
        assert r.json()["error"]["param"] == param, fields


def test_a_developer_manages_only_their_own_keys(lab: Lab) -> None:
    project, _ = setup(lab)
    theirs = create(lab.admin, lab, project).json()["record"]
    developer, _ = project_member(lab.control, lab.services, lab.database, lab.id, "developer", project["id"])
    mine = create(developer, lab, project)
    assert mine.status_code == 201, mine.text
    listed = developer.get(lab.path + "/api-keys").json()["items"]
    assert [k["id"] for k in listed] == [mine.json()["record"]["id"]]  # not the admin's
    assert developer.delete(lab.path + f"/api-keys/{theirs['id']}").status_code == 404
    rotate = developer.post(lab.path + f"/api-keys/{theirs['id']}/rotate", json={"overlap_hours": 1})
    assert rotate.status_code == 404
    account = lab.admin.post(
        lab.path + "/service-accounts", json={"project_id": project["id"], "name": "Nightly", "owner_id": lab.admin_id}
    ).json()
    assert create(developer, lab, project, service_account_id=account["id"]).status_code == 403
    other = lab.admin.post(lab.path + "/projects", json={"name": "Search", "owner_id": str(lab.admin_id)}).json()
    assert create(developer, lab, other).status_code == 422  # not a project of theirs
    assert developer.delete(lab.path + f"/api-keys/{mine.json()['record']['id']}").status_code == 204


def test_a_project_admin_manages_the_keys_of_their_project_only(lab: Lab) -> None:
    project, _ = setup(lab)
    other = lab.admin.post(lab.path + "/projects", json={"name": "Search", "owner_id": str(lab.admin_id)}).json()
    here = create(lab.admin, lab, project).json()["record"]
    there = create(lab.admin, lab, other).json()["record"]
    admin, _ = project_member(lab.control, lab.services, lab.database, lab.id, "project_admin", project["id"])
    assert [k["id"] for k in admin.get(lab.path + "/api-keys").json()["items"]] == [here["id"]]
    assert admin.delete(lab.path + f"/api-keys/{there['id']}").status_code == 404
    assert admin.delete(lab.path + f"/api-keys/{here['id']}").status_code == 204


def test_a_replaced_key_works_during_the_overlap_and_a_revoked_key_leaves_at_once(lab: Lab) -> None:
    project, _ = setup(lab)
    old = create(lab.admin, lab, project).json()
    r = lab.admin.post(lab.path + f"/api-keys/{old['record']['id']}/rotate", json={"overlap_hours": 2})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["key"] != old["key"] and new["record"]["name"] == old["record"]["name"]
    fingerprints = {hashlib.sha256(k.encode()).hexdigest() for k in (old["key"], new["key"])}
    keys = wait_for_keys(lab, lambda ks: {k["fingerprint"] for k in ks} == fingerprints)
    ends = {k["id"]: datetime.fromisoformat(k["expires_at"]) for k in keys}
    assert ends[old["record"]["id"]] <= datetime.now(UTC) + timedelta(hours=2, minutes=1)
    again = lab.admin.post(lab.path + f"/api-keys/{old['record']['id']}/rotate", json={"overlap_hours": 2})
    assert again.status_code == 409  # replaced already
    assert lab.admin.delete(lab.path + f"/api-keys/{new['record']['id']}").status_code == 204
    keys = wait_for_keys(lab, lambda ks: [k["id"] for k in ks] == [old["record"]["id"]])
    assert lab.admin.delete(lab.path + f"/api-keys/{new['record']['id']}").status_code == 409  # revoked already
    (entries,) = owner_row(
        lab.services,
        lab.database,
        "select count(*) from ops.audit_events where organization_id = %s and action in"
        " ('api_key.create', 'api_key.rotate', 'api_key.revoke')",
        [lab.id],
    )
    assert entries == 4  # two made, one replaced, one revoked


def test_a_suspended_owner_or_an_archived_project_takes_the_key_out(lab: Lab) -> None:
    project, _ = setup(lab)
    developer, _ = project_member(lab.control, lab.services, lab.database, lab.id, "developer", project["id"])
    mine = create(developer, lab, project).json()["record"]
    admins = create(lab.admin, lab, project).json()["record"]
    wait_for_keys(lab, lambda ks: {k["id"] for k in ks} == {mine["id"], admins["id"]})
    person = lab.admin.get(lab.path + f"/members/{mine['user_id']}")
    assert person.status_code == 200, person.text
    suspended = lab.admin.patch(
        lab.path + f"/members/{mine['user_id']}",
        json={"status": "suspended"},
        headers={"If-Match": person.headers["etag"]},
    )
    assert suspended.status_code == 200, suspended.text
    wait_for_keys(lab, lambda ks: [k["id"] for k in ks] == [admins["id"]])
    etag = lab.admin.get(lab.path + f"/projects/{project['id']}").headers["etag"]
    archived = lab.admin.patch(
        lab.path + f"/projects/{project['id']}", json={"status": "archived"}, headers={"If-Match": etag}
    )
    assert archived.status_code == 200, archived.text
    wait_for_keys(lab, lambda ks: ks == [])


def test_a_platform_owner_who_is_not_a_member_is_told_to_use_a_service_account(lab: Lab) -> None:
    project, _ = setup(lab)
    r = create(lab.owner, lab, project)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "not_allowed"


def test_replacing_a_key_checks_its_settings_as_making_one_does(lab: Lab) -> None:
    project, _ = setup(lab)
    team = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Blue"}).json()
    with_team = create(lab.admin, lab, project, team_id=team["id"]).json()["record"]
    plain = create(lab.admin, lab, project).json()["record"]
    assert lab.admin.delete(lab.path + f"/teams/{team['id']}").status_code in (200, 204)
    r = lab.admin.post(lab.path + f"/api-keys/{with_team['id']}/rotate", json={"overlap_hours": 1})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "team_id"), r.text
    etag = lab.admin.get(lab.path + f"/projects/{project['id']}").headers["etag"]
    archived = lab.admin.patch(
        lab.path + f"/projects/{project['id']}", json={"status": "archived"}, headers={"If-Match": etag}
    )
    assert archived.status_code == 200, archived.text
    r = lab.admin.post(lab.path + f"/api-keys/{plain['id']}/rotate", json={"overlap_hours": 1})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "project_archived"), r.text


def test_a_key_of_a_removed_team_leaves_the_published_settings(lab: Lab) -> None:
    project, _ = setup(lab)
    team = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Blue"}).json()
    with_team = create(lab.admin, lab, project, team_id=team["id"]).json()["record"]
    plain = create(lab.admin, lab, project).json()["record"]
    wait_for_keys(lab, lambda ks: {k["id"] for k in ks} == {with_team["id"], plain["id"]})
    assert lab.admin.delete(lab.path + f"/teams/{team['id']}").status_code in (200, 204)
    wait_for_keys(lab, lambda ks: [k["id"] for k in ks] == [plain["id"]])


def test_a_developer_names_only_a_team_they_are_in_and_an_admin_any_team(lab: Lab) -> None:
    project, _ = setup(lab)
    developer, email = project_member(lab.control, lab.services, lab.database, lab.id, "developer", project["id"])
    (me,) = owner_row(
        lab.services, lab.database, "select user_id from identity.password_logins where login_email = %s", [email]
    )
    theirs = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Red"}).json()
    mine = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Blue"}).json()
    put = lab.admin.put(lab.path + f"/teams/{mine['id']}/members", json=[{"user_id": str(me), "is_lead": False}])
    assert put.status_code in (200, 204), put.text
    r = create(developer, lab, project, team_id=theirs["id"])
    assert (r.status_code, r.json()["error"]["param"]) == (422, "team_id"), r.text
    assert create(developer, lab, project, team_id=mine["id"]).status_code == 201
    assert create(developer, lab, project).status_code == 201  # no team at all
    assert create(lab.admin, lab, project, team_id=theirs["id"]).status_code == 201  # manages all keys here


def test_a_developer_out_of_the_key_team_cannot_replace_it_but_an_admin_can(lab: Lab) -> None:
    project, _ = setup(lab)
    developer, email = project_member(lab.control, lab.services, lab.database, lab.id, "developer", project["id"])
    (me,) = owner_row(
        lab.services, lab.database, "select user_id from identity.password_logins where login_email = %s", [email]
    )
    team = lab.admin.post(lab.path + "/teams", json={"project_id": project["id"], "name": "Blue"}).json()
    put = lab.admin.put(lab.path + f"/teams/{team['id']}/members", json=[{"user_id": str(me), "is_lead": False}])
    assert put.status_code in (200, 204), put.text
    key = create(developer, lab, project, team_id=team["id"]).json()["record"]
    assert lab.admin.put(lab.path + f"/teams/{team['id']}/members", json=[]).status_code in (200, 204)
    r = developer.post(lab.path + f"/api-keys/{key['id']}/rotate", json={"overlap_hours": 1})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "key_team_left"), r.text
    r = lab.admin.post(lab.path + f"/api-keys/{key['id']}/rotate", json={"overlap_hours": 1})
    assert r.status_code == 201, r.text  # an admin manages every key of the project
