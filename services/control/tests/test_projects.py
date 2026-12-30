"""Step 1.10: projects, teams, service accounts and workload identities, and project roles that count only there."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import (
    Client,
    Services,
    address,
    confirmed,
    member,
    new_org,
    owner_row,
    sign_in,
    signed_in_member,
    user_id_of,
    with_app,
)
from llm_shared.region import REGIONS_DIR, load_region

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"
ISSUER = "https://sts.example.com"  # on the test region's list of token issuers, see conftest.control_env


def project_member(
    control: Client, services: Services, database: tuple[str, Path], org: uuid.UUID, role: str, project: str
) -> tuple[TestClient, str]:
    """A signed-in member whose only role is a project role, for this one project."""
    client = control()
    email = address()
    confirmed(client, services, email)
    member(services, database, org, email)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, project_id, granted_by)"
            " select %s, user_id, %s, %s, user_id from identity.password_logins where login_email = %s",
            [org, role, project, email],
        )
    assert sign_in(client, email).json() == {"status": "signed_in"}
    with_app(client)
    return client, email


def new_project(admin: TestClient, org: uuid.UUID, owner: str, **fields: Any) -> dict[str, Any]:
    r = admin.post(
        ORG.format(org) + "/projects", json={"name": "Made-up " + uuid.uuid4().hex[:8], "owner_id": owner, **fields}
    )
    assert r.status_code == 201, r.text
    found: dict[str, Any] = r.json()
    return found


def a_request(
    services: Services, database: tuple[str, Path], org: uuid.UUID, project: str, team: str, user: str
) -> str:
    """One made-up usage record, as the Gateway writes it."""
    request = str(uuid.uuid4())
    with services.connect(database[0]) as c:
        c.execute(
            "insert into usage.requests (organization_id, id, project_id, team_id, user_id, kind, source, api_format,"
            " gateway_environment, requested_name, outcome, gateway_status, started_at, total_ms, attempt_count,"
            " input_tokens, output_tokens, cost_usd, run_id) values (%s, %s, %s, %s, %s, 'chat', 'api',"
            " 'chat_completions', 'production', 'test-chat', 'success', 200, now(), 900, 1, 100, 50, 0.0003, 'r1')",
            [org, request, project, team, user],
        )
    return request


def audited(services: Services, database: tuple[str, Path], action: str, resource: str) -> int:
    (n,) = owner_row(
        services,
        database,
        "select count(*) from ops.audit_events where action = %s and resource_id = %s",
        [action, resource],
    )
    return int(n)


@pytest.fixture
def admin_of(control: Client, services: Services, database: tuple[str, Path]) -> tuple[uuid.UUID, TestClient, str]:
    """A new organization, its signed-in admin, and the admin's user ID."""
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    return org, admin, user_id_of(services, database, email)


# Projects ---------------------------------------------------------------------------------------------------------


def test_a_project_starts_with_safe_settings_and_changes_with_its_etag(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    project = new_project(admin, org, me, cost_centre="CC-104")
    assert project["content_logging"] == "off"  # prompts are not saved until someone chooses to
    assert (project["environment"], project["data_level"], project["on_mismatch"]) == (
        "production",
        "internal",
        "reject",
    )
    assert (project["status"], project["route_ids"], project["cost_centre"]) == ("active", [], "CC-104")
    assert audited(services, database, "project.create", project["id"]) == 1

    one = ORG.format(org) + f"/projects/{project['id']}"
    got = admin.get(one)
    assert got.json() == project
    r = admin.patch(one, json={"data_level": "confidential"})
    assert (r.status_code, r.json()["error"]["code"]) == (428, "if_match_required")
    r = admin.patch(
        one, json={"data_level": "confidential", "status": "archived"}, headers={"If-Match": got.headers["etag"]}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["data_level"], r.json()["status"]) == ("confidential", "archived")
    assert r.headers["etag"] != got.headers["etag"]
    r = admin.patch(one, json={"name": "x"}, headers={"If-Match": got.headers["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (412, "changed_by_someone_else")
    assert audited(services, database, "project.change", project["id"]) == 1


def test_a_project_names_an_active_person_of_its_organization_and_a_name_of_its_own(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    projects = ORG.format(org) + "/projects"
    r = admin.post(projects, json={"name": "Search", "owner_id": str(uuid.uuid4())})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "owner_id")
    other_org = new_org(services, database)
    _, stranger = signed_in_member(control, services, database, other_org, "analyst")
    r = admin.post(projects, json={"name": "Search", "owner_id": user_id_of(services, database, stranger)})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "owner_id")
    assert admin.post(projects, json={"name": "Search", "owner_id": me}).status_code == 201
    r = admin.post(projects, json={"name": "Search", "owner_id": me})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "name_taken")


def test_a_project_may_call_only_routes_of_its_organization(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    other = new_org(services, database)
    route, foreign = str(uuid.uuid4()), str(uuid.uuid4())
    with services.connect(database[0]) as c:
        c.execute(
            "insert into gateway.routes (organization_id, id, name) values (%s, %s, 'chat-default')", [org, route]
        )
        c.execute(
            "insert into gateway.routes (organization_id, id, name) values (%s, %s, 'chat-default')", [other, foreign]
        )
    r = admin.post(ORG.format(org) + "/projects", json={"name": "Chat", "owner_id": me, "route_ids": [foreign]})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "route_ids")
    assert new_project(admin, org, me, route_ids=[route])["route_ids"] == [route]


# Project roles count only in their own project ----------------------------------------------------------------------


def test_a_project_admin_manages_their_own_projects_and_sees_nothing_of_others(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    mine, theirs = new_project(admin, org, me), new_project(admin, org, me)
    o = ORG.format(org)
    their_team = admin.post(o + "/teams", json={"project_id": theirs["id"], "name": "Theirs"}).json()
    their_account = admin.post(
        o + "/service-accounts", json={"project_id": theirs["id"], "name": "batch", "owner_id": me}
    ).json()
    pa, _ = project_member(control, services, database, org, "project_admin", mine["id"])

    assert [p["id"] for p in pa.get(o + "/projects").json()["items"]] == [mine["id"]]
    assert pa.get(o + f"/projects/{theirs['id']}").status_code == 404
    assert pa.patch(o + f"/projects/{theirs['id']}", json={"name": "x"}, headers={"If-Match": "x"}).status_code == 404
    r = pa.post(o + "/projects", json={"name": "Mine too", "owner_id": me})
    assert (r.status_code, r.json()["error"]["code"]) == (
        403,
        "not_allowed",
    )  # a new project is for the whole organization

    # Their own project: they change it, and add a team and a service account.
    got = pa.get(o + f"/projects/{mine['id']}")
    assert (
        pa.patch(
            o + f"/projects/{mine['id']}", json={"cost_centre": "CC-7"}, headers={"If-Match": got.headers["etag"]}
        ).status_code
        == 200
    )
    team = pa.post(o + "/teams", json={"project_id": mine["id"], "name": "Search"})
    assert team.status_code == 201, team.text
    account = pa.post(o + "/service-accounts", json={"project_id": mine["id"], "name": "batch", "owner_id": me})
    assert account.status_code == 201, account.text

    # Nothing of the other project: not its teams, not its service accounts, not even in lists.
    assert [t["id"] for t in pa.get(o + "/teams").json()["items"]] == [team.json()["id"]]
    assert pa.get(o + "/teams", params={"project_id": theirs["id"]}).json()["items"] == []
    assert pa.get(o + f"/teams/{their_team['id']}").status_code == 404
    assert pa.get(o + f"/teams/{their_team['id']}/members").status_code == 404
    assert pa.put(o + f"/teams/{their_team['id']}/members", json=[]).status_code == 404
    assert pa.delete(o + f"/teams/{their_team['id']}").status_code == 404
    r = pa.post(o + "/teams", json={"project_id": theirs["id"], "name": "Sneaky"})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "project_id")  # as for a project that does not exist
    r = pa.patch(
        o + f"/teams/{team.json()['id']}", json={"project_id": theirs["id"]}, headers={"If-Match": team.headers["etag"]}
    )
    assert (r.status_code, r.json()["error"]["param"]) == (422, "project_id")
    assert [s["id"] for s in pa.get(o + "/service-accounts").json()["items"]] == [account.json()["id"]]
    assert pa.get(o + f"/service-accounts/{their_account['id']}").status_code == 404
    assert pa.delete(o + f"/service-accounts/{their_account['id']}").status_code == 404
    assert pa.get(o + f"/service-accounts/{their_account['id']}/workload-identities").status_code == 404
    r = pa.post(
        o + f"/service-accounts/{their_account['id']}/workload-identities",
        json={"issuer": ISSUER, "subject": "x", "audience": "y"},
    )
    assert r.status_code == 404
    # The other project's things are untouched.
    assert admin.get(o + f"/teams/{their_team['id']}").json()["status"] == "active"
    assert admin.get(o + f"/service-accounts/{their_account['id']}").json()["status"] == "active"


def test_a_developer_reads_their_project_and_changes_nothing(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    mine, theirs = new_project(admin, org, me), new_project(admin, org, me)
    o = ORG.format(org)
    dev, _ = project_member(control, services, database, org, "developer", mine["id"])
    got = dev.get(o + f"/projects/{mine['id']}")
    assert got.status_code == 200
    r = dev.patch(o + f"/projects/{mine['id']}", json={"name": "x"}, headers={"If-Match": got.headers["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_allowed")
    assert dev.get(o + f"/projects/{theirs['id']}").status_code == 404
    assert [p["id"] for p in dev.get(o + "/projects").json()["items"]] == [mine["id"]]
    # A project role opens no other page of the organization.
    assert dev.get(o + "/members").status_code == 403


def test_a_project_role_that_ran_out_opens_nothing(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    mine = new_project(admin, org, me)
    pa, email = project_member(control, services, database, org, "project_admin", mine["id"])
    with services.connect(database[0]) as c:
        c.execute(
            "update tenancy.role_assignments set expires_at = now() - interval '1 minute'"
            " where user_id = (select user_id from identity.password_logins where login_email = %s)",
            [email],
        )
    assert pa.get(ORG.format(org) + f"/projects/{mine['id']}").status_code == 403


# Teams ------------------------------------------------------------------------------------------------------------


def test_a_team_has_members_and_leads_from_its_organization(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    team = admin.post(o + "/teams", json={"project_id": project["id"], "name": "Search"})
    assert team.status_code == 201 and team.json()["status"] == "active"
    one = o + f"/teams/{team.json()['id']}"
    assert admin.get(one).json() == team.json()
    r = admin.post(o + "/teams", json={"project_id": project["id"], "name": "Search"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "name_taken")

    _, someone = signed_in_member(control, services, database, org, "analyst")
    person = user_id_of(services, database, someone)
    members = [{"user_id": me, "is_lead": True}, {"user_id": person}]
    assert admin.put(one + "/members", json=members).status_code == 204
    found = admin.get(one + "/members").json()["items"]
    assert sorted((m["user_id"], m["is_lead"]) for m in found) == sorted([(me, True), (person, False)])
    assert audited(services, database, "team.replace_members", team.json()["id"]) == 1

    # Only people of this organization, each once.
    r = admin.put(one + "/members", json=[{"user_id": str(uuid.uuid4())}])
    assert (r.status_code, r.json()["error"]["param"]) == (422, "user_id")
    r = admin.put(one + "/members", json=[{"user_id": me}, {"user_id": me, "is_lead": True}])
    assert (r.status_code, r.json()["error"]["param"]) == (422, "user_id")
    assert admin.put(one + "/members", json=[{"user_id": person}]).status_code == 204
    assert [m["user_id"] for m in admin.get(one + "/members").json()["items"]] == [person]


def test_a_team_cannot_move_to_another_project_once_it_has_usage(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    first, second = new_project(admin, org, me), new_project(admin, org, me)
    team = admin.post(o + "/teams", json={"project_id": first["id"], "name": "Search"})
    one = o + f"/teams/{team.json()['id']}"
    moved = admin.patch(one, json={"project_id": second["id"]}, headers={"If-Match": team.headers["etag"]})
    assert moved.status_code == 200 and moved.json()["project_id"] == second["id"]  # no usage yet

    a_request(services, database, org, second["id"], team.json()["id"], me)
    r = admin.patch(one, json={"project_id": first["id"]}, headers={"If-Match": moved.headers["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "team_has_usage")
    assert admin.get(one).json()["project_id"] == second["id"]
    renamed = admin.patch(one, json={"name": "Search and maps"}, headers={"If-Match": moved.headers["etag"]})
    assert renamed.status_code == 200  # everything else still changes


def test_a_removed_person_leaves_all_teams_and_old_usage_stays_with_the_team(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], control: Client
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    teams = [admin.post(o + "/teams", json={"project_id": project["id"], "name": n}).json()["id"] for n in ("A", "B")]
    _, someone = signed_in_member(control, services, database, org, "analyst")
    person = user_id_of(services, database, someone)
    for team in teams:
        admin.put(o + f"/teams/{team}/members", json=[{"user_id": person}])
    request = a_request(services, database, org, project["id"], teams[0], person)

    assert admin.delete(o + f"/members/{person}").status_code == 204
    for team in teams:
        assert admin.get(o + f"/teams/{team}/members").json()["items"] == []
    (team_of_usage,) = owner_row(services, database, "select team_id from usage.requests where id = %s", [request])
    assert str(team_of_usage) == teams[0]


def test_removing_a_team_archives_it_and_keeps_its_usage(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    team = admin.post(o + "/teams", json={"project_id": project["id"], "name": "Search"}).json()["id"]
    admin.put(o + f"/teams/{team}/members", json=[{"user_id": me}])
    request = a_request(services, database, org, project["id"], team, me)
    assert admin.delete(o + f"/teams/{team}").status_code == 204
    assert admin.get(o + f"/teams/{team}").json()["status"] == "archived"
    assert admin.get(o + f"/teams/{team}/members").json()["items"] == []
    (still,) = owner_row(services, database, "select team_id from usage.requests where id = %s", [request])
    assert str(still) == team
    assert audited(services, database, "team.remove", team) == 1


def test_nothing_new_goes_into_an_archived_project(
    admin_of: tuple[uuid.UUID, TestClient, str],
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me, status="archived")
    r = admin.post(o + "/teams", json={"project_id": project["id"], "name": "Late"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "project_archived")
    r = admin.post(o + "/service-accounts", json={"project_id": project["id"], "name": "late", "owner_id": me})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "project_archived")


# Service accounts and workload identities -------------------------------------------------------------------------


def test_a_service_account_belongs_to_a_project_and_is_no_person(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    made = admin.post(
        o + "/service-accounts", json={"project_id": project["id"], "name": "nightly-batch", "owner_id": me}
    )
    assert made.status_code == 201, made.text
    account = made.json()
    assert (account["status"], account["project_id"], account["owner_id"]) == ("active", project["id"], me)
    one = o + f"/service-accounts/{account['id']}"
    assert admin.get(one).json() == account
    r = admin.post(o + "/service-accounts", json={"project_id": project["id"], "name": "nightly-batch", "owner_id": me})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "name_taken")

    # It can never sign in to the website: it is no person, so it has no account, no membership and no role.
    (people,) = owner_row(services, database, "select count(*) from identity.users where id = %s", [account["id"]])
    assert people == 0
    r = admin.post(o + "/role-assignments", json={"user_id": account["id"], "role_code": "analyst"})
    assert r.status_code == 404

    suspended = admin.patch(one, json={"status": "suspended"}, headers={"If-Match": made.headers["etag"]})
    assert suspended.status_code == 200 and suspended.json()["status"] == "suspended"
    assert audited(services, database, "service_account.change", account["id"]) == 1


def test_removing_a_service_account_ends_its_workload_identities(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    account = admin.post(
        o + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": me}
    ).json()
    ids = o + f"/service-accounts/{account['id']}/workload-identities"
    made = admin.post(ids, json={"issuer": ISSUER, "subject": "app-" + uuid.uuid4().hex, "audience": "llm-gateway"})
    assert made.status_code == 201, made.text
    assert admin.delete(o + f"/service-accounts/{account['id']}").status_code == 204
    assert admin.get(o + f"/service-accounts/{account['id']}").status_code == 404
    assert [s["id"] for s in admin.get(o + "/service-accounts").json()["items"]] == []
    (revoked,) = owner_row(
        services, database, "select revoked_at from tenancy.workload_identities where id = %s", [made.json()["id"]]
    )
    assert revoked is not None
    assert audited(services, database, "service_account.remove", account["id"]) == 1


def test_a_workload_identity_comes_only_from_an_issuer_the_region_allows(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    account = admin.post(
        o + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": me}
    ).json()
    ids = o + f"/service-accounts/{account['id']}/workload-identities"
    subject = "app-" + uuid.uuid4().hex
    for issuer in (
        "https://sts.example.org",  # not on the region's list
        "http://sts.example.com",  # not https
        "https://postgres",  # a name inside the copy's own network is no token issuer
        "https://user@sts.example.com",
        "https://sts.example.com:8443",
        "https://sts.example.com/?x=1",
    ):
        r = admin.post(ids, json={"issuer": issuer, "subject": subject, "audience": "llm-gateway"})
        assert (r.status_code, r.json()["error"]["param"]) == (422, "issuer"), issuer

    made = admin.post(ids, json={"issuer": ISSUER + "/tenant-1", "subject": subject, "audience": "llm-gateway"})
    assert made.status_code == 201, made.text
    found = made.json()
    assert (found["issuer"], found["subject"], found["created_by"], found["revoked_at"]) == (
        ISSUER + "/tenant-1",
        subject,
        me,
        None,
    )
    assert audited(services, database, "workload_identity.create", found["id"]) == 1

    # One workload acts as one service account only, in the whole region.
    again = admin.post(ids, json={"issuer": ISSUER + "/tenant-1", "subject": subject, "audience": "llm-gateway"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "workload_registered")

    assert admin.delete(ids + f"/{found['id']}").status_code == 204
    listed = admin.get(ids).json()["items"]
    assert [(w["id"], w["revoked_at"] is not None) for w in listed] == [(found["id"], True)]
    assert admin.delete(ids + f"/{found['id']}").status_code == 404
    assert (
        admin.post(
            ids, json={"issuer": ISSUER + "/tenant-1", "subject": subject, "audience": "llm-gateway"}
        ).status_code
        == 201
    )


def test_workload_identities_ask_for_a_recent_code(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    account = admin.post(
        o + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": me}
    ).json()
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.sessions set second_factor_at = now() - interval '30 minutes' where user_id = %s", [me]
        )
    r = admin.post(
        o + f"/service-accounts/{account['id']}/workload-identities",
        json={"issuer": ISSUER, "subject": "s", "audience": "a"},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (403, "confirm_it_is_you")


def test_every_region_starts_without_token_issuers() -> None:
    for path in REGIONS_DIR.glob("*.toml"):
        assert load_region(path.stem, None).token_issuer_hosts == [], path.name


# Customers stay separate ------------------------------------------------------------------------------------------


def test_customer_a_finds_nothing_of_customer_b_even_through_its_own_address(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    a, b = new_org(services, database), new_org(services, database)
    b_admin, b_email = signed_in_member(control, services, database, b, "organization_admin")
    b_me = user_id_of(services, database, b_email)
    ob = ORG.format(b)
    project = new_project(b_admin, b, b_me)
    team = b_admin.post(ob + "/teams", json={"project_id": project["id"], "name": "Search"}).json()
    b_admin.put(ob + f"/teams/{team['id']}/members", json=[{"user_id": b_me}])
    account = b_admin.post(
        ob + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": b_me}
    ).json()
    wid = b_admin.post(
        ob + f"/service-accounts/{account['id']}/workload-identities",
        json={"issuer": ISSUER, "subject": "b-" + uuid.uuid4().hex, "audience": "llm-gateway"},
    ).json()

    a_admin, a_email = signed_in_member(control, services, database, a, "organization_admin")
    a_me = user_id_of(services, database, a_email)
    oa = ORG.format(a)
    p, t, s = project["id"], team["id"], account["id"]
    for method, path, extra in (
        ("GET", f"/projects/{p}", {}),
        ("PATCH", f"/projects/{p}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
        ("GET", f"/teams/{t}", {}),
        ("PATCH", f"/teams/{t}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
        ("DELETE", f"/teams/{t}", {}),
        ("GET", f"/teams/{t}/members", {}),
        ("PUT", f"/teams/{t}/members", {"json": [{"user_id": a_me}]}),
        ("GET", f"/service-accounts/{s}", {}),
        ("PATCH", f"/service-accounts/{s}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
        ("DELETE", f"/service-accounts/{s}", {}),
        ("GET", f"/service-accounts/{s}/workload-identities", {}),
        (
            "POST",
            f"/service-accounts/{s}/workload-identities",
            {"json": {"issuer": ISSUER, "subject": "a", "audience": "a"}},
        ),
        ("DELETE", f"/service-accounts/{s}/workload-identities/{wid['id']}", {}),
    ):
        r = a_admin.request(method, oa + path, **extra)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found"), (method, path)
    for path, body in (
        ("/teams", {"project_id": p, "name": "Mine"}),
        ("/service-accounts", {"project_id": p, "name": "mine", "owner_id": a_me}),
    ):
        r = a_admin.post(oa + path, json=body)
        assert (r.status_code, r.json()["error"]["param"]) == (422, "project_id"), path
    r = a_admin.post(oa + "/projects", json={"name": "Mine", "owner_id": b_me})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "owner_id")
    for path in ("/projects", "/teams", "/service-accounts"):
        assert a_admin.get(oa + path).json()["items"] == [], path

    # B's things are all still there, unchanged.
    assert b_admin.get(ob + f"/projects/{p}").json() == project
    assert b_admin.get(ob + f"/teams/{t}").json()["name"] == "Search"
    assert [m["user_id"] for m in b_admin.get(ob + f"/teams/{t}/members").json()["items"]] == [b_me]
    assert b_admin.get(ob + f"/service-accounts/{s}").json()["status"] == "active"
    assert b_admin.get(ob + f"/service-accounts/{s}/workload-identities").json()["items"][0]["revoked_at"] is None


def test_a_service_account_set_to_removed_is_removed_with_its_workload_identities(
    admin_of: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    made = admin.post(o + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": me})
    account = made.json()["id"]
    workload = admin.post(
        o + f"/service-accounts/{account}/workload-identities",
        json={"issuer": ISSUER, "subject": "app-" + uuid.uuid4().hex, "audience": "llm-gateway"},
    ).json()["id"]
    r = admin.patch(
        o + f"/service-accounts/{account}", json={"status": "removed"}, headers={"If-Match": made.headers["etag"]}
    )
    assert r.status_code == 200 and r.json()["status"] == "removed"
    assert admin.get(o + f"/service-accounts/{account}").status_code == 404
    (revoked,) = owner_row(
        services, database, "select revoked_at from tenancy.workload_identities where id = %s", [workload]
    )
    assert revoked is not None
    assert audited(services, database, "service_account.remove", account) == 1


def test_an_archived_team_takes_nobody(admin_of: tuple[uuid.UUID, TestClient, str]) -> None:
    org, admin, me = admin_of
    o = ORG.format(org)
    project = new_project(admin, org, me)
    team = admin.post(o + "/teams", json={"project_id": project["id"], "name": "Old", "status": "archived"}).json()[
        "id"
    ]
    r = admin.put(o + f"/teams/{team}/members", json=[{"user_id": me}])
    assert (r.status_code, r.json()["error"]["code"]) == (409, "team_archived")
