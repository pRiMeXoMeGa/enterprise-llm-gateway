"""What the website's people, project and settings pages need from Control (step 1.13): role names in /me, a short
list of names for project admins, the region's emergency accounts, and bringing back a suspended organization."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import (
    Client,
    Services,
    member,
    new_org,
    new_project,
    owner_row,
    platform_owner,
    project_member,
    signed_in_member,
    user_id_of,
)

ORG = "/api/v1/organizations/{}"
REGION = "/api/v1/region"


# Role names in /me ---------------------------------------------------------------------------------------------


def test_me_names_my_roles_in_each_organization_and_only_mine(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, other = new_org(services, database), new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    project = new_project(admin, org, admin.get("/api/v1/me").json()["user"]["id"])
    person, email = project_member(control, services, database, org, "developer", project["id"])
    member(services, database, other, email, "analyst")
    ends = datetime.now(UTC) + timedelta(days=5)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, expires_at, granted_by)"
            " select %s, user_id, 'auditor', %s, user_id from identity.password_logins where login_email = %s",
            [org, ends, email],
        )
        # A role that ran out is no role.
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, expires_at, granted_by)"
            " select %s, user_id, 'security_admin', now() - interval '1 day', user_id"
            " from identity.password_logins where login_email = %s",
            [org, email],
        )
    shown = {o["id"]: o["roles"] for o in person.get("/api/v1/me").json()["organizations"]}
    mine = sorted(shown[str(org)], key=lambda r: r["role_code"])
    assert [(r["role_code"], r["project_id"]) for r in mine] == [("auditor", None), ("developer", project["id"])]
    assert datetime.fromisoformat(mine[0]["expires_at"]) == ends
    assert mine[1]["expires_at"] is None
    assert [r["role_code"] for r in shown[str(other)]] == ["analyst"]
    # Customer A's admin sees only their own role, never the person's.
    (admins,) = [o["roles"] for o in admin.get("/api/v1/me").json()["organizations"]]
    assert [r["role_code"] for r in admins] == ["organization_admin"]


# A short list of names ------------------------------------------------------------------------------------------


def test_a_project_admin_sees_only_names_and_addresses_of_active_people(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, admin_email = signed_in_member(control, services, database, org, "organization_admin")
    me = user_id_of(services, database, admin_email)
    project = new_project(admin, org, me)
    pa, pa_email = project_member(control, services, database, org, "project_admin", project["id"])
    _, gone_email = signed_in_member(control, services, database, org, "analyst")
    gone = user_id_of(services, database, gone_email)
    etag = admin.get(ORG.format(org) + f"/members/{gone}").headers["etag"]
    r = admin.patch(ORG.format(org) + f"/members/{gone}", json={"status": "suspended"}, headers={"If-Match": etag})
    assert r.status_code == 200

    found = pa.get(ORG.format(org) + "/member-names")
    assert found.status_code == 200, found.text
    items = found.json()["items"]
    assert {i["user_id"] for i in items} == {me, user_id_of(services, database, pa_email)}
    assert all(set(i) == {"user_id", "display_name", "contact_email"} for i in items)
    assert {i["contact_email"] for i in items} == {admin_email, pa_email}

    searched = pa.get(ORG.format(org) + "/member-names", params={"search": pa_email[:20]}).json()["items"]
    assert [i["contact_email"] for i in searched] == [pa_email]
    first = pa.get(ORG.format(org) + "/member-names", params={"limit": 1}).json()
    rest = pa.get(ORG.format(org) + "/member-names", params={"cursor": first["next_cursor"]}).json()
    assert len(first["items"] + rest["items"]) == 2
    # An organization admin may use it too; the full list of people stays closed to the project admin.
    assert admin.get(ORG.format(org) + "/member-names").status_code == 200
    assert pa.get(ORG.format(org) + "/members").status_code == 403


def test_a_developer_and_customer_b_get_no_names(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, other = new_org(services, database), new_org(services, database)
    admin, admin_email = signed_in_member(control, services, database, org, "organization_admin")
    project = new_project(admin, org, user_id_of(services, database, admin_email))
    dev, _ = project_member(control, services, database, org, "developer", project["id"])
    assert dev.get(ORG.format(org) + "/member-names").status_code == 403
    # A project admin, and even an admin, of customer B finds nothing of customer A.
    b_admin, b_email = signed_in_member(control, services, database, other, "organization_admin")
    b_project = new_project(b_admin, other, user_id_of(services, database, b_email))
    b_pa, _ = project_member(control, services, database, other, "project_admin", b_project["id"])
    for client in (b_admin, b_pa):
        r = client.get(ORG.format(org) + "/member-names")
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found")
    names = b_pa.get(ORG.format(other) + "/member-names").json()["items"]
    assert admin_email not in {i["contact_email"] for i in names}


def test_a_project_role_that_ran_out_gives_no_names(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, admin_email = signed_in_member(control, services, database, org, "organization_admin")
    project = new_project(admin, org, user_id_of(services, database, admin_email))
    pa, email = project_member(control, services, database, org, "project_admin", project["id"])
    with services.connect(database[0]) as c:
        c.execute(
            "update tenancy.role_assignments set expires_at = now() - interval '1 minute'"
            " where user_id = (select user_id from identity.password_logins where login_email = %s)",
            [email],
        )
    assert pa.get(ORG.format(org) + "/member-names").status_code == 403


# The region's emergency accounts ---------------------------------------------------------------------------------


def test_a_platform_owner_sees_the_emergency_accounts_without_their_addresses(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    owner = platform_owner(control, services, database)
    r = owner.get(REGION + "/emergency-accounts")
    assert r.status_code == 200, r.text
    accounts = r.json()
    assert len(accounts) >= 1
    assert all(set(a) == {"user_id", "display_name", "last_used_at", "has_second_factor"} for a in accounts)
    assert "@" not in r.text
    # Nobody else learns that the page exists, not even an organization admin.
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    assert admin.get(REGION + "/emergency-accounts").status_code == 404


# Bringing back a suspended organization --------------------------------------------------------------------------


def test_a_platform_owner_brings_back_a_suspended_organization_with_a_reason(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    owner = platform_owner(control, services, database)
    path = REGION + f"/organizations/{org}"
    r = owner.post(path + "/restore", json={"reason": "Paid again"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "not_suspended")
    assert owner.post(path + "/suspend", json={"reason": "Unpaid"}).status_code == 200
    assert admin.get(ORG.format(org)).status_code == 404

    r = owner.post(path + "/restore", json={"reason": "Paid again"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    assert admin.get(ORG.format(org)).status_code == 200  # the same access as before
    (before, after, reason) = owner_row(
        services,
        database,
        "select before_value, after_value, reason from ops.audit_events"
        " where organization_id = %s and action = 'organization.restore'",
        [org],
    )
    assert (before, after, reason) == ({"status": "suspended"}, {"status": "active"}, "Paid again")
    assert owner.post(REGION + f"/organizations/{uuid.uuid4()}/restore", json={"reason": "x"}).status_code == 404
    assert owner.post(path + "/restore", json={"reason": " "}).status_code == 422


def test_only_a_platform_owner_with_a_recent_code_brings_one_back(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    owner = platform_owner(control, services, database)
    assert owner.post(REGION + f"/organizations/{org}/suspend", json={"reason": "Unpaid"}).status_code == 200
    # The organization's own admin cannot bring it back.
    assert admin.post(REGION + f"/organizations/{org}/restore", json={"reason": "x"}).status_code == 404
    # A platform owner whose code is old is asked for a fresh one.
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.sessions set second_factor_at = now() - interval '30 minutes'"
            " where user_id in (select user_id from identity.platform_owners)"
        )
    r = owner.post(REGION + f"/organizations/{org}/restore", json={"reason": "x"})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "confirm_it_is_you")
    (status,) = owner_row(services, database, "select status from tenancy.organizations where id = %s", [org])
    assert status == "suspended"
