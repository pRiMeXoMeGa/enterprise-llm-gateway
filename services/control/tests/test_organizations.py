"""Step 1.09: organizations, roles, people and invitations, and the one permission check behind them."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import APIRouter, Depends
from pydantic import SecretStr

from conftest import (
    ROOT,
    Client,
    Services,
    address,
    api_routes,
    confirmed,
    fill,
    mails,
    new_org,
    owner_row,
    platform_owner,
    sign_in,
    signed_in_member,
    token,
    trial_region,
    user_id_of,
)
from llm_control.database import Actor, Database
from llm_control.operations import Guard, check_routes, guarded, operations
from llm_control.people import Giver, NewRole, People
from llm_control.permissions import Permissions

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"
REGION = "/api/v1/region"


def slug() -> str:
    return "made-up-" + uuid.uuid4().hex[:10]


# The one permission check ------------------------------------------------------------------------------------------


def test_the_permission_list_says_what_the_api_file_says() -> None:
    api = yaml.safe_load((ROOT / "api" / "control.openapi.yaml").read_text(encoding="utf-8"))
    documented = {
        op["operationId"]: (op["x-permission"], op.get("x-second-factor", False))
        for ops in api["paths"].values()
        for op in ops.values()
    }
    assert {k: (v.permission, v.second_factor) for k, v in operations().items()} == documented


def test_every_route_of_an_organization_or_the_region_has_the_one_check(control: Client) -> None:
    routes = api_routes(control().app)
    scoped = [r for r in routes if r.path.startswith(("/api/v1/organizations/", "/api/v1/region/"))]
    assert len(scoped) >= 30
    assert [r.name for r in scoped if not guarded(r)] == []
    for route in scoped:
        assert operations()[route.name].permission != "signed_in", route.name


def test_a_route_without_the_check_or_outside_the_api_file_cannot_start(control: Client) -> None:
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")

    @router.get("/made-up", name="listDomains")
    async def unchecked() -> None:
        return None

    with pytest.raises(LookupError, match="no permission check"):
        check_routes(api_routes(router))

    guard = next(
        d.call
        for r in api_routes(control().app)
        if guarded(r)
        for d in r.dependant.dependencies
        if isinstance(d.call, Guard)
    )
    router = APIRouter(prefix="/api/v1/organizations/{organization_id}")

    @router.get("/made-up", name="madeUpOperation", dependencies=[Depends(guard)])
    async def unknown() -> None:
        return None

    with pytest.raises(LookupError, match="not an operation of the API file"):
        check_routes(api_routes(router))


ROLE_COLUMNS = {
    "Platform owner": "platform_owner",
    "Organization admin": "organization_admin",
    "Security admin": "security_admin",
    "Finance admin": "finance_admin",
    "Project admin": "project_admin",
    "Developer": "developer",
    "Analyst": "analyst",
    "Auditor": "auditor",
    "Service account": "service_account",
    "Prompt reader": "prompt_reader",
}


def documented_roles() -> dict[str, set[str]]:
    """The table "What each role may do" in docs/identity-and-access.md."""
    text = (ROOT / "docs" / "identity-and-access.md").read_text(encoding="utf-8")
    table = text[text.index("| Permission |") :].split("\n\n")[0].splitlines()
    header = [c.strip() for c in table[0].strip("|").split("|")][1:]
    found: dict[str, set[str]] = {ROLE_COLUMNS[h]: set() for h in header}
    for line in table[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        permission = cells[0].strip("`")
        for role, cell in zip(header, cells[1:], strict=True):
            if cell == "yes":
                found[ROLE_COLUMNS[role]].add(permission)
    return found


def test_every_role_against_every_permission_is_as_documented(services: Services, database: tuple[str, Path]) -> None:
    with services.connect(database[0]) as c:
        rows = c.execute("select role_code, permission from tenancy.role_permissions").fetchall()
    stored: dict[str, set[str]] = {}
    for role, permission in rows:
        stored.setdefault(role, set()).add(permission)
    assert stored == documented_roles()
    named = {n for o in operations().values() for n in o.permission.split(" or ")}
    every_permission = named - {"public", "signed_in", "refresh_cookie"}
    assert every_permission <= set().union(*stored.values()), "every permission of the API file is held by a role"


@pytest.mark.parametrize("role", ["organization_admin", "security_admin", "finance_admin", "analyst", "auditor"])
def test_a_member_may_do_exactly_what_their_role_gives(
    services: Services, database: tuple[str, Path], login_settings: Any, role: str
) -> None:
    org = new_org(services, database)
    email = address()
    with services.connect(database[0]) as c:
        (user,) = c.execute(
            "insert into identity.users (display_name, contact_email, status) values ('Ana', %s, 'active')"
            " returning id",
            [email],
        ).fetchone() or (None,)
        c.execute("insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)", [org, user])
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, granted_by)"
            " values (%s, %s, %s, %s)",
            [org, user, role, user],
        )
    db = Database(login_settings("app_sign_in"))
    try:
        assert Permissions(db).of(user, org) == frozenset(documented_roles()[role])
    finally:
        db.close()


@pytest.fixture
def login_settings(services: Services, database: tuple[str, Path]) -> Any:
    from conftest import login_env
    from llm_control.settings import LoginSettings

    def make(login: str) -> LoginSettings:
        env = login_env(services, database[0])
        return LoginSettings(
            database_host=env["DATABASE_HOST"],
            database_port=int(env["DATABASE_PORT"]),
            database_name=env["DATABASE_NAME"],
            database_user=login,
            database_password=SecretStr((database[1] / login).read_text(encoding="utf-8").strip()),
        )

    return make


def test_region_pages_are_for_platform_owners_only(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    for method, path in [
        ("GET", "/organizations"),
        ("POST", "/organizations"),
        ("GET", "/organization-totals?from=2026-01-01T00:00:00Z&until=2026-02-01T00:00:00Z"),
        ("POST", f"/organizations/{org}/suspend"),
        ("GET", "/locations"),
        ("POST", "/locations"),
        ("DELETE", "/locations/azure-uaenorth"),
    ]:
        r = admin.request(method, REGION + path, json={})
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found"), (method, path)


# Organizations --------------------------------------------------------------------------------------------------


def test_an_organization_is_created_with_its_budget_and_first_admin(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    owner = platform_owner(control, services, database)
    first_admin = address()
    body = {"name": "Contoso", "slug": slug(), "first_admin_email": first_admin, "monthly_budget_usd": "2500.50"}
    r = owner.post(REGION + "/organizations", json=body)
    assert r.status_code == 201, r.text
    org = r.json()["id"]
    assert r.json()["status"] == "active" and r.json()["time_zone"] == "Asia/Dubai"
    (amount, period) = owner_row(
        services, database, "select amount_usd, period from gateway.budgets where organization_id = %s", [org]
    )
    assert (str(amount), period) == ("2500.50", "month")
    (actions,) = owner_row(
        services,
        database,
        # Publishing the new company's settings follows in the background, with an entry of its own.
        "select array_agg(action order by position) from ops.audit_events where organization_id = %s"
        " and action <> 'settings.publish'",
        [org],
    )
    assert actions == ["organization.create"]
    again = owner.post(REGION + "/organizations", json={**body, "first_admin_email": address()})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "slug_taken")
    listed = owner.get(REGION + "/organizations", params={"limit": 200}).json()["items"]
    assert org in {o["id"] for o in listed}

    # The first administrator signs up from the mail, and is the organization's admin once the address is confirmed.
    (invited,) = mails(services, first_admin)
    assert "Contoso" in invited and "7 days" in invited
    joining = control()
    r = joining.post(
        "/api/v1/auth/sign-up",
        json={
            "email": first_admin,
            "password": "quiet-mountain-lakes-at-dawn",
            "display_name": "Ana",
            "invitation_token": token(invited),
        },
    )
    assert r.status_code == 202
    confirm = [m for m in mails(services, first_admin) if "/verify-email" in m][-1]
    assert joining.post("/api/v1/auth/verify-email", json={"token": token(confirm)}).status_code == 204
    user = user_id_of(services, database, first_admin)
    (roles,) = owner_row(
        services,
        database,
        "select array_agg(role_code) from tenancy.role_assignments where organization_id = %s and user_id = %s",
        [org, user],
    )
    assert roles == ["organization_admin"]


def test_an_organization_waits_for_the_first_setup(
    control: Client, services: Services, database: tuple[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = platform_owner(control, services, database)
    monkeypatch.setattr("llm_control.first_setup.FirstSetup.finished", lambda _: False)
    r = owner.post(REGION + "/organizations", json={"name": "Contoso", "slug": slug(), "first_admin_email": address()})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "setup_not_finished")


def test_unknown_models_are_refused_and_nothing_is_saved(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    owner = platform_owner(control, services, database)
    name = slug()
    r = owner.post(
        REGION + "/organizations",
        json={"name": "Contoso", "slug": name, "first_admin_email": address(), "model_ids": [str(uuid.uuid4())]},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (422, "model_not_found")
    (count,) = owner_row(services, database, "select count(*) from tenancy.organizations where slug = %s", [name])
    assert count == 0


def test_suspending_an_organization_shuts_its_people_out_at_once(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    assert admin.get(ORG.format(org)).status_code == 200
    owner = platform_owner(control, services, database)
    r = owner.post(REGION + f"/organizations/{org}/suspend", json={"reason": "The contract ended"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert admin.get(ORG.format(org)).status_code == 404
    assert admin.get("/api/v1/me").status_code == 200  # their own account stays
    (reason,) = owner_row(
        services,
        database,
        "select reason from ops.audit_events where organization_id = %s and action = 'organization.suspend'",
        [org],
    )
    assert reason == "The contract ended"
    assert owner.post(REGION + f"/organizations/{uuid.uuid4()}/suspend", json={"reason": "x"}).status_code == 404


def test_totals_count_people_but_show_no_requests(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    signed_in_member(control, services, database, org, "analyst")
    owner = platform_owner(control, services, database)
    r = owner.get(
        REGION + "/organization-totals", params={"from": "2026-01-01T00:00:00Z", "until": "2027-01-01T00:00:00Z"}
    )
    assert r.status_code == 200
    mine = next(t for t in r.json() if t["organization_id"] == str(org))
    assert mine == {
        "organization_id": str(org),
        "people": 1,
        "requests": 0,
        "requests_without_price": 0,
        "monthly_budget_usd": None,
        "cost_usd": "0",
    }


def test_only_locations_of_the_region_file_can_be_approved(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    owner = platform_owner(control, services, database)
    r = owner.post(REGION + "/locations", json={"code": "made-up-elsewhere"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "location_not_in_region_file")
    r = owner.post(REGION + "/locations", json={"code": "azure-uaenorth"})
    assert r.status_code == 201, r.text
    assert r.json()["description"].startswith("Our own servers on Azure")
    again = owner.post(REGION + "/locations", json={"code": "azure-uaenorth"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "location_added")
    assert "azure-uaenorth" in {x["code"] for x in owner.get(REGION + "/locations").json()["items"]}
    assert owner.delete(REGION + "/locations/azure-uaenorth").status_code == 204
    assert owner.delete(REGION + "/locations/azure-uaenorth").status_code == 404


# The organization's own settings -----------------------------------------------------------------------------------


def test_the_organization_changes_with_its_etag(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    r = admin.get(ORG.format(org))
    etag = r.headers["etag"]
    assert admin.patch(ORG.format(org), json={"name": "Contoso"}).status_code == 428
    r = admin.patch(ORG.format(org), json={"name": "Contoso", "time_zone": "Asia/Dubai"}, headers={"If-Match": etag})
    assert r.status_code == 200 and r.json()["name"] == "Contoso"
    assert admin.patch(ORG.format(org), json={"name": "Old"}, headers={"If-Match": etag}).status_code == 412
    wrong = admin.patch(ORG.format(org), json={"time_zone": "Mars/Base"}, headers={"If-Match": r.headers["etag"]})
    assert wrong.status_code == 422
    analyst, _ = signed_in_member(control, services, database, org, "analyst")
    r = analyst.patch(ORG.format(org), json={"name": "x"}, headers={"If-Match": r.headers["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_allowed")


# People ------------------------------------------------------------------------------------------------------------


def test_people_can_be_listed_searched_suspended_and_restored(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    person, email = signed_in_member(control, services, database, org, "analyst")
    user = user_id_of(services, database, email)
    found = admin.get(ORG.format(org) + "/members", params={"search": email[:20]}).json()["items"]
    assert [m["user_id"] for m in found] == [user]
    assert found[0]["roles"][0]["role_code"] == "analyst"
    first = admin.get(ORG.format(org) + "/members", params={"limit": 1}).json()
    rest = admin.get(ORG.format(org) + "/members", params={"limit": 5, "cursor": first["next_cursor"]}).json()
    assert len(first["items"] + rest["items"]) == 2

    path = ORG.format(org) + f"/members/{user}"
    etag = admin.get(path).headers["etag"]
    r = admin.patch(path, json={"status": "suspended"}, headers={"If-Match": etag})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert person.get("/api/v1/me").status_code == 401  # suspending signed them out
    assert admin.get(ORG.format(org) + "/members", params={"status": "suspended"}).json()["items"][0]["user_id"] == user
    r = admin.patch(path, json={"status": "active"}, headers={"If-Match": r.headers["etag"]})
    assert r.status_code == 200 and r.json()["status"] == "active"


def test_a_removed_person_keeps_their_account_and_loses_their_roles(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    person, email = signed_in_member(control, services, database, org, "analyst")
    user = user_id_of(services, database, email)
    assert admin.delete(ORG.format(org) + f"/members/{user}").status_code == 204
    assert admin.get(ORG.format(org) + f"/members/{user}").status_code == 404
    assert person.get(ORG.format(org)).status_code == 404
    assert person.get("/api/v1/me").status_code == 200
    (roles,) = owner_row(services, database, "select count(*) from tenancy.role_assignments where user_id = %s", [user])
    assert roles == 0


def test_signing_a_person_out_everywhere(control: Client, services: Services, database: tuple[str, Path]) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    person, email = signed_in_member(control, services, database, org, "analyst")
    user = user_id_of(services, database, email)
    assert admin.post(ORG.format(org) + f"/members/{user}/end-sessions").status_code == 204
    assert person.get("/api/v1/me").status_code == 401
    (reason,) = owner_row(
        services, database, "select end_reason from identity.sessions where user_id = %s limit 1", [user]
    )
    assert reason == "admin"


def test_the_last_organization_admin_stays(control: Client, services: Services, database: tuple[str, Path]) -> None:
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    me = user_id_of(services, database, email)
    path = ORG.format(org) + f"/members/{me}"
    for r in (
        admin.delete(path),
        admin.patch(path, json={"status": "suspended"}, headers={"If-Match": admin.get(path).headers["etag"]}),
    ):
        assert (r.status_code, r.json()["error"]["code"]) == (409, "last_admin")
    role = next(x for x in admin.get(path).json()["roles"] if x["role_code"] == "organization_admin")
    r = admin.delete(ORG.format(org) + f"/role-assignments/{role['id']}")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "last_admin")

    # With a second admin, the first may go.
    _, other = signed_in_member(control, services, database, org, "organization_admin")
    assert admin.delete(ORG.format(org) + f"/role-assignments/{role['id']}").status_code == 204
    assert other


# Roles -------------------------------------------------------------------------------------------------------------


def test_roles_are_given_and_taken_away(control: Client, services: Services, database: tuple[str, Path]) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    _, email = signed_in_member(control, services, database, org, "analyst")
    user = user_id_of(services, database, email)
    roles = ORG.format(org) + "/role-assignments"
    ends = (datetime.now(UTC) + timedelta(days=90)).isoformat()
    r = admin.post(roles, json={"user_id": user, "role_code": "security_admin", "expires_at": ends})
    assert r.status_code == 201, r.text
    assert r.json()["granted_by"] == admin.get("/api/v1/me").json()["user"]["id"]
    assert r.json()["from_microsoft"] is False
    again = admin.post(roles, json={"user_id": user, "role_code": "security_admin"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "role_given")
    r2 = admin.post(roles, json={"user_id": user, "role_code": "developer"})
    assert (r2.status_code, r2.json()["error"]["code"]) == (422, "validation_failed")  # needs a project
    r3 = admin.post(roles, json={"user_id": user, "role_code": "developer", "project_id": str(uuid.uuid4())})
    assert (r3.status_code, r3.json()["error"]["code"]) == (422, "validation_failed")  # no such project here
    r4 = admin.post(roles, json={"user_id": str(uuid.uuid4()), "role_code": "analyst"})
    assert r4.status_code == 404
    r5 = admin.post(roles, json={"user_id": user, "role_code": "platform_owner"})
    assert r5.status_code == 422
    # A finance admin may change prices, which an organization admin may not: only a platform owner gives it.
    r6 = admin.post(roles, json={"user_id": user, "role_code": "finance_admin"})
    assert (r6.status_code, r6.json()["error"]["code"]) == (403, "role_above_yours")
    assert admin.delete(roles + f"/{r.json()['id']}").status_code == 204
    assert admin.delete(roles + f"/{r.json()['id']}").status_code == 404


def test_nobody_gives_a_role_with_more_rights_than_their_own(
    services: Services, database: tuple[str, Path], login_settings: Any
) -> None:
    org = new_org(services, database)
    with services.connect(database[0]) as c:
        (giver,) = c.execute(
            "insert into identity.users (display_name, contact_email) values ('Lee', %s) returning id", [address()]
        ).fetchone() or (None,)
        (user,) = c.execute(
            "insert into identity.users (display_name, contact_email) values ('Ana', %s) returning id", [address()]
        ).fetchone() or (None,)
        c.execute("insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)", [org, user])
    db = Database(login_settings("app_control"))
    try:
        people = People(db, lambda *_: 0)
        actor = Actor("user", giver)
        # Someone who may manage people, but holds only the rights of an analyst.
        analyst_rights = documented_roles()["analyst"] | {"members.read", "members.manage"}
        weak = Giver(actor, frozenset(analyst_rights))
        for role in ("organization_admin", "security_admin", "finance_admin", "auditor"):
            with pytest.raises(Exception, match="more rights") as e:
                people.give_role(org, weak, NewRole(user, role))
            assert getattr(e.value, "code", None) == "role_above_yours"
        assert people.give_role(org, weak, NewRole(user, "analyst"))["role_code"] == "analyst"
        with pytest.raises(Exception, match="more rights"):
            people.invite(org, weak, [address()], "auditor", None, None)
    finally:
        db.close()


def test_prompt_reading_is_given_by_an_admin_to_someone_else_for_a_while(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, admin_email = signed_in_member(control, services, database, org, "organization_admin")
    _, email = signed_in_member(control, services, database, org, "security_admin")
    user = user_id_of(services, database, email)
    roles = ORG.format(org) + "/role-assignments"
    soon = (datetime.now(UTC) + timedelta(days=10)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=31)).isoformat()
    base = {"user_id": user, "role_code": "prompt_reader"}
    for body, field in [
        ({**base, "expires_at": soon}, "reason"),
        ({**base, "reason": "Checking a complaint"}, "expires_at"),
        ({**base, "reason": "Checking a complaint", "expires_at": later}, "expires_at"),
    ]:
        r = admin.post(roles, json=body)
        assert (r.status_code, r.json()["error"]["param"]) == (422, field), body
    mine = {**base, "user_id": user_id_of(services, database, admin_email), "reason": "x", "expires_at": soon}
    r = admin.post(roles, json=mine)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_for_yourself")
    r = admin.post(roles, json={**base, "reason": "Checking a complaint", "expires_at": soon})
    assert r.status_code == 201, r.text
    (reason,) = owner_row(
        services,
        database,
        "select reason from ops.audit_events where action = 'role.give' and resource_id = %s",
        [r.json()["id"]],
    )
    assert reason == "Checking a complaint"


# Invitations -------------------------------------------------------------------------------------------------------


def test_people_are_invited_and_join_with_their_confirmed_address(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    first, second = address(), address()
    r = admin.post(ORG.format(org) + "/invitations", json={"emails": [first, second], "role_code": "analyst"})
    assert r.status_code == 201, r.text
    assert {i["email"] for i in r.json()["items"]} == {first, second}
    assert "token" not in str(r.json())
    listed = admin.get(ORG.format(org) + "/invitations", params={"limit": 200}).json()["items"]
    assert {first, second} <= {i["email"] for i in listed}

    # Someone else, signed in with another address, cannot use the link.
    link = token(mails(services, first)[0])
    other_email = address()
    other = control()
    confirmed(other, services, other_email)
    sign_in(other, other_email)
    r = other.post("/api/v1/me/invitations/accept", json={"token": link})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "invitation_for_another_address")

    # The invited person, with a confirmed account at that address, joins with the role.
    invited = control()
    confirmed(invited, services, first)
    sign_in(invited, first)
    r = invited.post("/api/v1/me/invitations/accept", json={"token": link})
    assert r.status_code == 200 and r.json() == {"organization_id": str(org)}
    assert invited.get(ORG.format(org)).status_code == 200
    r = invited.post("/api/v1/me/invitations/accept", json={"token": link})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "link_not_valid")  # once only
    (actions,) = owner_row(
        services,
        database,
        "select array_agg(action order by position) from ops.audit_events where organization_id = %s"
        " and action like 'invitation.%%'",
        [org],
    )
    assert actions == ["invitation.create", "invitation.create", "invitation.accept"]


def test_a_withdrawn_replaced_or_old_invitation_does_not_work(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    email = address()
    invitations = ORG.format(org) + "/invitations"
    admin.post(invitations, json={"emails": [email], "role_code": "analyst"})
    replaced = token(mails(services, email)[0])
    made = admin.post(invitations, json={"emails": [email], "role_code": "auditor"}).json()["items"][0]
    person = control()
    confirmed(person, services, email)
    sign_in(person, email)
    accept = "/api/v1/me/invitations/accept"
    assert person.post(accept, json={"token": replaced}).json()["error"]["code"] == "link_not_valid"
    newest = token([m for m in mails(services, email) if "invited" in m][-1])
    assert admin.delete(invitations + f"/{made['id']}").status_code == 204
    assert person.post(accept, json={"token": newest}).json()["error"]["code"] == "link_not_valid"

    admin.post(invitations, json={"emails": [email], "role_code": "analyst"})
    old = token([m for m in mails(services, email) if "invited" in m][-1])
    with services.connect(database[0]) as c:
        c.execute(
            "update tenancy.invitations set expires_at = now() - interval '1 second'"
            " where email = %s and accepted_at is null and cancelled_at is null",
            [email],
        )
    assert person.post(accept, json={"token": old}).json()["error"]["code"] == "link_not_valid"


def test_prompt_reading_is_never_given_by_invitation(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    r = admin.post(ORG.format(org) + "/invitations", json={"emails": [address()], "role_code": "prompt_reader"})
    assert r.status_code == 422


def test_signing_up_from_an_invitation_with_another_address_joins_nothing(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    invited = address()
    admin.post(ORG.format(org) + "/invitations", json={"emails": [invited], "role_code": "analyst"})
    link = token(mails(services, invited)[0])
    other = address()
    client = control()
    r = client.post(
        "/api/v1/auth/sign-up",
        json={
            "email": other,
            "password": "quiet-mountain-lakes-at-dawn",
            "display_name": "Ana",
            "invitation_token": link,
        },
    )
    assert r.status_code == 202
    assert client.post("/api/v1/auth/verify-email", json={"token": token(mails(services, other)[0])}).status_code == 204
    (count,) = owner_row(
        services,
        database,
        "select count(*) from tenancy.organization_members where organization_id = %s"
        " and user_id = (select user_id from identity.password_logins where login_email = %s)",
        [org, other],
    )
    assert count == 0


# Customer A never reaches customer B ------------------------------------------------------------------------------

# Every operation on one organization, as an administrator of A tries it against B. Each one must look like
# nothing is there. A new operation of an organization must be added here: the test after this one checks that.
TRIES: dict[str, tuple[str, str, dict[str, Any]]] = {
    "getOrganization": ("GET", "", {}),
    "changeOrganization": ("PATCH", "", {"json": {"name": "x"}, "headers": {"If-Match": "{org_etag}"}}),
    "listMembers": ("GET", "/members", {}),
    "listMemberNames": ("GET", "/member-names", {}),
    "getMember": ("GET", "/members/{user}", {}),
    "changeMember": ("PATCH", "/members/{user}", {"json": {"status": "suspended"}, "headers": {"If-Match": "x"}}),
    "removeMember": ("DELETE", "/members/{user}", {}),
    "endMemberSessions": ("POST", "/members/{user}/end-sessions", {}),
    "listRoleAssignments": ("GET", "/role-assignments", {}),
    "createRoleAssignment": ("POST", "/role-assignments", {"json": {"user_id": "{user}", "role_code": "analyst"}}),
    "removeRoleAssignment": ("DELETE", "/role-assignments/{role}", {}),
    "listInvitations": ("GET", "/invitations", {}),
    "createInvitation": ("POST", "/invitations", {"json": {"emails": ["{email}"], "role_code": "analyst"}}),
    "removeInvitation": ("DELETE", "/invitations/{invitation}", {}),
    "listDomains": ("GET", "/domains", {}),
    "createDomain": ("POST", "/domains", {"json": {"domain": "made-up-b.example"}}),
    "changeDomain": ("PATCH", "/domains/{domain}", {"json": {"require_microsoft": True}, "headers": {"If-Match": "x"}}),
    "verifyDomain": ("POST", "/domains/{domain}/verify", {}),
    "removeDomain": ("DELETE", "/domains/{domain}", {}),
    "listMicrosoftTenants": ("GET", "/microsoft-tenants", {}),
    "createMicrosoftTenant": ("POST", "/microsoft-tenants", {"json": {}}),
    "changeMicrosoftTenant": (
        "PATCH",
        "/microsoft-tenants/{tenant}",
        {"json": {"create_users_on_first_sign_in": False}, "headers": {"If-Match": "x"}},
    ),
    "removeMicrosoftTenant": ("DELETE", "/microsoft-tenants/{tenant}", {}),
    "listMicrosoftRoles": ("GET", "/microsoft-roles", {}),
    "replaceMicrosoftRoles": ("PUT", "/microsoft-roles", {"json": []}),
    "listProjects": ("GET", "/projects", {}),
    "createProject": ("POST", "/projects", {"json": {"name": "x", "owner_id": "{user}"}}),
    "getProject": ("GET", "/projects/{project}", {}),
    "changeProject": ("PATCH", "/projects/{project}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
    "listTeams": ("GET", "/teams", {}),
    "createTeam": ("POST", "/teams", {"json": {"project_id": "{project}", "name": "x"}}),
    "getTeam": ("GET", "/teams/{team}", {}),
    "changeTeam": ("PATCH", "/teams/{team}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
    "removeTeam": ("DELETE", "/teams/{team}", {}),
    "replaceTeamMembers": ("PUT", "/teams/{team}/members", {"json": []}),
    "listTeamMembers": ("GET", "/teams/{team}/members", {}),
    "listServiceAccounts": ("GET", "/service-accounts", {}),
    "createServiceAccount": (
        "POST",
        "/service-accounts",
        {"json": {"project_id": "{project}", "name": "x", "owner_id": "{user}"}},
    ),
    "getServiceAccount": ("GET", "/service-accounts/{account}", {}),
    "changeServiceAccount": (
        "PATCH",
        "/service-accounts/{account}",
        {"json": {"name": "x"}, "headers": {"If-Match": "x"}},
    ),
    "removeServiceAccount": ("DELETE", "/service-accounts/{account}", {}),
    "listWorkloadIdentities": ("GET", "/service-accounts/{account}/workload-identities", {}),
    "createWorkloadIdentity": (
        "POST",
        "/service-accounts/{account}/workload-identities",
        {"json": {"issuer": "https://sts.example.com", "subject": "x"}},
    ),
    "removeWorkloadIdentity": ("DELETE", "/service-accounts/{account}/workload-identities/{workload}", {}),
    "listProviderChoices": ("GET", "/providers", {}),  # the same list for everyone: the check is that B's is closed
    "listSubscriptions": ("GET", "/subscriptions", {}),
    "createSubscription": ("POST", "/subscriptions", {"json": {"provider_id": "{provider}", "name": "x"}}),
    "changeSubscription": (
        "PATCH",
        "/subscriptions/{subscription}",
        {"json": {"name": "x"}, "headers": {"If-Match": "x"}},
    ),
    "removeSubscription": ("DELETE", "/subscriptions/{subscription}", {}),
    "listAccounts": ("GET", "/accounts", {}),
    "createAccount": (
        "POST",
        "/accounts",
        {
            "json": {
                "subscription_id": "{subscription}",
                "name": "x",
                "connection_type": "openai_compatible",
                "sign_in_method": "private_network",
                "is_self_hosted": True,
                "endpoint_host": "ollama",
                "owner_id": "{user}",
            }
        },
    ),
    "getAccount": ("GET", "/accounts/{provider_account}", {}),
    "changeAccount": ("PATCH", "/accounts/{provider_account}", {"json": {"name": "x"}, "headers": {"If-Match": "x"}}),
    "removeAccount": ("DELETE", "/accounts/{provider_account}", {}),
    "testAccount": ("POST", "/accounts/{provider_account}/test", {}),
    "listCredentials": ("GET", "/accounts/{provider_account}/credentials", {}),
    "saveCredential": ("POST", "/accounts/{provider_account}/credentials", {"json": {"secret": "made-up-key-0000"}}),
    "restoreCredential": (
        "POST",
        "/accounts/{provider_account}/credentials/{credential}/restore",
        {"json": {"reason": "x"}},
    ),
    "listAllowedModels": ("GET", "/allowed-models", {}),
    "listApprovedLocations": ("GET", "/locations", {}),
    "discoverModels": ("POST", "/accounts/{provider_account}/discover", {}),
    "listDeployments": ("GET", "/deployments", {}),
    "createDeployment": (
        "POST",
        "/deployments",
        {
            "json": {
                "account_id": "{provider_account}",
                "model_id": "{model}",
                "provider_model_name": "x",
                "accepts_formats": ["chat_completions"],
                "processing_location": "this-computer",
            }
        },
    ),
    "getDeployment": ("GET", "/deployments/{deployment}", {}),
    "changeDeployment": (
        "PATCH",
        "/deployments/{deployment}",
        {"json": {"status": "disabled"}, "headers": {"If-Match": "x"}},
    ),
    "removeDeployment": ("DELETE", "/deployments/{deployment}", {}),
    "listAbilityTests": ("GET", "/deployments/{deployment}/ability-tests", {}),
    "testAbilities": ("POST", "/deployments/{deployment}/ability-tests", {}),
    "listProjectModels": ("GET", "/projects/{project}/models", {}),
    "allowProjectModel": ("POST", "/projects/{project}/models", {"json": {"model_id": "{model}"}}),
    "removeProjectModel": ("DELETE", "/projects/{project}/models/{model}", {}),
    "listPrices": ("GET", "/prices", {}),
    "listReleases": ("GET", "/settings-releases", {}),
    "getRelease": ("GET", "/settings-releases/1", {}),
    "listInstances": ("GET", "/gateway-instances", {}),
    "listApiKeys": ("GET", "/api-keys", {}),
    "createApiKey": (
        "POST",
        "/api-keys",
        {"json": {"project_id": "{project}", "name": "x", "expires_at": "2027-06-01T00:00:00Z"}},
    ),
    "rotateApiKey": ("POST", "/api-keys/{api_key}/rotate", {"json": {"overlap_hours": 1}}),
    "revokeApiKey": ("DELETE", "/api-keys/{api_key}", {}),
    "proposeContractPrice": (
        "POST",
        "/prices",
        {"json": {"model_id": "{model}", "source": "x", "lines": [{"unit": "input_token", "usd_per_million": "1"}]}},
    ),
    "approveContractPrice": ("POST", "/prices/{price}/approve", {}),
    "declineContractPrice": ("POST", "/prices/{price}/decline", {"json": {"reason": "Mine now"}}),
    "importPrices": (
        "POST",
        "/prices/import",
        {
            "content": "provider,model,unit,usd_per_million,source\ntest-model,test-chat,input_token,1,x\n",
            "headers": {"Content-Type": "text/csv"},
        },
    ),
    "estimateCost": ("POST", "/cost-estimate", {"json": {"model_id": "{model}", "quantities": {"input_token": 1}}}),
    "listHostingCosts": ("GET", "/hosting-costs", {"headers": {"Accept": "text/csv"}}),
    "addHostingCost": (
        "POST",
        "/hosting-costs",
        {
            "json": {
                "deployment_id": "{deployment}",
                "starts_at": "2027-01-01T00:00:00Z",
                "ends_at": "2027-01-02T00:00:00Z",
                "servers": "1",
                "cost_usd": "1",
            }
        },
    ),
    "listAuditEvents": ("GET", "/audit-events", {"headers": {"Accept": "text/csv"}}),
    "verifyAudit": ("POST", "/audit-events/verify", {}),
}


def test_every_operation_of_an_organization_is_tried_by_another_customer(control: Client) -> None:
    built = {r.name for r in api_routes(control().app) if r.path.startswith("/api/v1/organizations/")}
    assert built == set(TRIES), "add every new operation of an organization to TRIES, with what A tries on B"


def test_customer_a_cannot_reach_anything_of_customer_b(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    a, b = new_org(services, database), new_org(services, database)
    b_admin, _ = signed_in_member(control, services, database, b, "organization_admin")
    _, b_person = signed_in_member(control, services, database, b, "analyst")
    user = user_id_of(services, database, b_person)
    role = b_admin.get(ORG.format(b) + f"/members/{user}").json()["roles"][0]["id"]
    invitation = b_admin.post(ORG.format(b) + "/invitations", json={"emails": [address()], "role_code": "analyst"})
    domain = "made-up-" + uuid.uuid4().hex[:8] + ".example"
    b_admin.post(ORG.format(b) + "/domains", json={"domain": domain})
    tenant = str(uuid.uuid4())
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.microsoft_tenants (organization_id, tenant_id, approved_at) values (%s, %s, now())",
            [b, tenant],
        )
    project = str(uuid.uuid4())
    team, account, workload, api_key = (str(uuid.uuid4()) for _ in range(4))
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.projects (organization_id, id, name, owner_id) values (%s, %s, 'Search', %s)",
            [b, project, user],
        )
        c.execute(
            "insert into tenancy.teams (organization_id, id, project_id, name) values (%s, %s, %s, 'A')",
            [b, team, project],
        )
        c.execute(
            "insert into tenancy.service_accounts (organization_id, id, project_id, name, owner_id)"
            " values (%s, %s, %s, 'batch', %s)",
            [b, account, project, user],
        )
        c.execute(
            "insert into tenancy.workload_identities (organization_id, id, service_account_id, issuer, subject,"
            " audience, created_by) values (%s, %s, %s, 'https://sts.example.com', %s, 'y', %s)",
            [b, workload, account, uuid.uuid4().hex, user],
        )
        c.execute(
            "insert into gateway.api_keys (organization_id, id, project_id, user_id, name, key_prefix, last_four,"
            " key_hash, created_by, expires_at) values (%s, %s, %s, %s, 'Batch', 'gw_uae_abcd', 'wxyz', %s, %s,"
            " now() + interval '1 day')",
            [b, api_key, project, user, uuid.uuid4().bytes * 2, user],
        )
    subscription, provider_account, credential = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    with services.connect(database[0]) as c:
        (provider,) = c.execute("select id from catalog.providers where code = 'openai'").fetchone() or ()
        c.execute(
            "insert into gateway.provider_subscriptions (organization_id, id, provider_id, name)"
            " values (%s, %s, %s, 'Company')",
            [b, subscription, provider],
        )
        c.execute(
            "insert into gateway.provider_accounts (organization_id, id, subscription_id, name, connection_type,"
            " endpoint_host, owner_id) values (%s, %s, %s, 'Main', 'openai', 'ae.api.openai.com', %s)",
            [b, provider_account, subscription, user],
        )
        c.execute(
            "insert into gateway.credential_versions (organization_id, id, account_id, vault_ref, status, replaced_at,"
            " created_by) values (%s, %s, %s, %s, 'previous', now(), %s)",
            [b, credential, provider_account, f"provider-account-{provider_account}/{'0' * 32}", user],
        )
    # B's connected model and its price, on the test model, in a trial copy.
    trial_region(services, database)
    deployment, price = str(uuid.uuid4()), str(uuid.uuid4())
    with services.connect(database[0]) as c:
        (model,) = c.execute("select id from catalog.models where name = 'test-chat'").fetchone() or ()
        c.execute("insert into gateway.organization_models (organization_id, model_id) values (%s, %s)", [b, model])
        c.execute(
            "insert into gateway.deployments (organization_id, id, account_id, model_id, provider_model_name,"
            " accepts_formats, processing_location) values (%s, %s, %s, %s, 'test-chat', '{chat_completions}',"
            " 'this-computer')",
            [b, deployment, provider_account, model],
        )
        c.execute(
            "insert into gateway.project_models (organization_id, project_id, model_id) values (%s, %s, %s)",
            [b, project, model],
        )
        c.execute(
            "insert into catalog.price_versions (id, model_id, organization_id, valid_during, basis, source,"
            " proposed_by) values (%s, %s, %s, tstzrange(now() + interval '1 day', null), 'contract_price', 'x', %s)",
            [price, model, b, user],
        )
    names = {
        "provider": str(provider),
        "model": str(model),
        "deployment": deployment,
        "price": price,
        "subscription": subscription,
        "provider_account": provider_account,
        "credential": credential,
        "project": project,
        "team": team,
        "account": account,
        "workload": workload,
        "api_key": api_key,
        "user": user,
        "role": role,
        "invitation": invitation.json()["items"][0]["id"],
        "domain": domain,
        "tenant": tenant,
        "email": address(),
        "org_etag": b_admin.get(ORG.format(b)).headers["etag"],
    }
    a_admin, _ = signed_in_member(control, services, database, a, "organization_admin")
    for name, (method, path, extra) in TRIES.items():
        r = a_admin.request(method, ORG.format(b) + fill(path, names), **fill(extra, names))
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found"), name

    # A's own address, naming B's subscription, or B's account: as if it did not exist.
    _, _, made = TRIES["createAccount"]
    a_self = a_admin.get("/api/v1/me").json()["user"]["id"]
    r = a_admin.post(ORG.format(a) + "/accounts", **fill(made, {**names, "user": a_self}))
    assert (r.status_code, r.json()["error"]["param"]) == (422, "subscription_id")
    for path in (f"/accounts/{provider_account}", f"/accounts/{provider_account}/credentials"):
        assert a_admin.get(ORG.format(a) + path).status_code == 404
    r = a_admin.post(
        ORG.format(a) + f"/accounts/{provider_account}/credentials/{credential}/restore", json={"reason": "x"}
    )
    assert r.status_code == 404
    assert a_admin.get(ORG.format(a) + "/subscriptions").json()["items"] == []
    # B's connected model, its tests, its price and its account, asked for at A's own address.
    for method, path in (
        ("GET", f"/deployments/{deployment}"),
        ("DELETE", f"/deployments/{deployment}"),
        ("GET", f"/deployments/{deployment}/ability-tests"),
        ("POST", f"/deployments/{deployment}/ability-tests"),
        ("POST", f"/accounts/{provider_account}/discover"),
        ("GET", f"/projects/{project}/models"),
        ("DELETE", f"/projects/{project}/models/{model}"),
    ):
        assert a_admin.request(method, ORG.format(a) + path).status_code == 404, path
    a_finance, _ = signed_in_member(control, services, database, a, "finance_admin")
    assert a_finance.post(ORG.format(a) + f"/prices/{price}/approve").status_code == 404
    _, _, made = TRIES["createDeployment"]
    r = a_admin.post(ORG.format(a) + "/deployments", **fill(made, names))
    assert (r.status_code, r.json()["error"]["param"]) == (422, "account_id")
    assert a_admin.get(ORG.format(a) + "/deployments").json()["items"] == []
    # B's published settings and B's Gateway copies, asked for at A's own address: only A's own are there.
    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.gateway_instances (organization_id, instance_name, settings_version)"
            " values (%s, 'b-1', 1)",
            [b],
        )
    for path in ("/settings-releases", "/gateway-instances"):
        found = a_admin.get(ORG.format(a) + path).json()["items"]
        assert all(i["organization_id"] == str(a) for i in found), path
    b_versions = b_admin.get(ORG.format(b) + "/settings-releases").json()["items"]
    for v in b_versions:
        shown = a_admin.get(ORG.format(a) + f"/settings-releases/{v['version']}")
        assert shown.status_code == 404 or shown.json()["organization_id"] == str(a)
    assert price not in {p["id"] for p in a_admin.get(ORG.format(a) + "/prices").json()["items"]}
    # B's key, and a key in B's project, asked for at A's own address: as if they did not exist.
    assert a_admin.get(ORG.format(a) + "/api-keys").json()["items"] == []
    assert a_admin.delete(ORG.format(a) + f"/api-keys/{api_key}").status_code == 404
    assert a_admin.post(ORG.format(a) + f"/api-keys/{api_key}/rotate", json={"overlap_hours": 1}).status_code == 404
    _, _, made = TRIES["createApiKey"]
    r = a_admin.post(ORG.format(a) + "/api-keys", **fill(made, names))
    assert (r.status_code, r.json()["error"]["param"]) == (422, "project_id")
    assert a_admin.get(ORG.format(a) + "/allowed-models").json()["items"] == []

    # And B's things are still all there, unchanged.
    assert b_admin.get(ORG.format(b) + f"/members/{user}").json()["status"] == "active"
    assert len(b_admin.get(ORG.format(b) + "/invitations").json()["items"]) == 1
    assert a_admin.get(ORG.format(a) + "/members").json()["items"][0]["contact_email"] != b_person
    # Asking A's own address for B's records finds nothing either.
    assert a_admin.get(ORG.format(a) + f"/members/{user}").status_code == 404
    assert a_admin.delete(ORG.format(a) + f"/role-assignments/{role}").status_code == 404
    assert a_admin.delete(ORG.format(a) + f"/invitations/{names['invitation']}").status_code == 404
    r = a_admin.post(ORG.format(a) + "/role-assignments", json={"user_id": user, "role_code": "analyst"})
    assert r.status_code == 404


# Found by the review of step 1.09 -----------------------------------------------------------------------------------


def test_inviting_asks_for_a_recent_code_like_giving_a_role(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.sessions set second_factor_at = now() - interval '30 minutes'"
            " where user_id = (select user_id from identity.password_logins where login_email = %s)",
            [email],
        )
    r = admin.post(ORG.format(org) + "/invitations", json={"emails": [address()], "role_code": "organization_admin"})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "confirm_it_is_you")


def test_microsoft_role_links_give_no_role_above_your_own(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    tenant = str(uuid.uuid4())
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.microsoft_tenants (organization_id, tenant_id, approved_at) values (%s, %s, now())",
            [org, tenant],
        )
    links = ORG.format(org) + "/microsoft-roles"
    r = admin.put(links, json=[{"tenant_id": tenant, "entra_role": "Gateway.Finance", "role_code": "finance_admin"}])
    assert (r.status_code, r.json()["error"]["code"]) == (403, "role_above_yours")
    ok = [{"tenant_id": tenant, "entra_role": "Gateway.Security", "role_code": "security_admin"}]
    assert admin.put(links, json=ok).status_code == 204


def test_a_platform_owner_outside_the_organization_cannot_give_prompt_reading(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    _, email = signed_in_member(control, services, database, org, "organization_admin")
    owner = platform_owner(control, services, database)
    soon = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    body = {
        "user_id": user_id_of(services, database, email),
        "role_code": "prompt_reader",
        "reason": "x",
        "expires_at": soon,
    }
    r = owner.post(ORG.format(org) + "/role-assignments", json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "role_above_yours")


def test_an_admin_role_that_will_end_does_not_keep_the_organization_going(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    _, other = signed_in_member(control, services, database, org, "analyst")
    roles = ORG.format(org) + "/role-assignments"
    soon = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = admin.post(
        roles,
        json={"user_id": user_id_of(services, database, other), "role_code": "organization_admin", "expires_at": soon},
    )
    assert r.status_code == 201, r.text
    me = user_id_of(services, database, email)
    mine = next(
        x
        for x in admin.get(ORG.format(org) + f"/members/{me}").json()["roles"]
        if x["role_code"] == "organization_admin"
    )
    r = admin.delete(roles + f"/{mine['id']}")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "last_admin")


def test_a_role_that_ran_out_can_be_given_again_by_hand_or_by_invitation(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    person, email = signed_in_member(control, services, database, org, "analyst")
    user = user_id_of(services, database, email)
    roles = ORG.format(org) + "/role-assignments"

    def ran_out() -> None:
        with services.connect(database[0]) as c:
            c.execute(
                "update tenancy.role_assignments set expires_at = now() - interval '1 day'"
                " where user_id = %s and role_code = 'auditor'",
                [user],
            )

    assert admin.post(roles, json={"user_id": user, "role_code": "auditor"}).status_code == 201
    ran_out()
    r = admin.post(roles, json={"user_id": user, "role_code": "auditor"})
    assert r.status_code == 201, r.text and r.json()["expires_at"] is None
    ran_out()
    admin.post(ORG.format(org) + "/invitations", json={"emails": [email], "role_code": "auditor"})
    link = token([m for m in mails(services, email) if "invited" in m][-1])
    assert person.post("/api/v1/me/invitations/accept", json={"token": link}).status_code == 200
    (working,) = owner_row(
        services,
        database,
        "select count(*) from tenancy.role_assignments where user_id = %s and role_code = 'auditor'"
        " and (expires_at is null or expires_at > now())",
        [user],
    )
    assert working == 1


def test_the_invitation_mail_names_the_organization_in_its_subject() -> None:
    from llm_control.mail_texts import mail

    sent = mail("invitation", "en", "made-up@northwind.example", organization="Contoso", link="https://x", days="7")
    assert sent.subject == "You are invited to Contoso"


def test_totals_show_each_organizations_monthly_budget(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    owner = platform_owner(control, services, database)
    body = {"name": "Contoso", "slug": slug(), "first_admin_email": address(), "monthly_budget_usd": "1200.00"}
    org = owner.post(REGION + "/organizations", json=body).json()["id"]
    without = new_org(services, database)
    r = owner.get(
        REGION + "/organization-totals", params={"from": "2026-01-01T00:00:00Z", "until": "2027-01-01T00:00:00Z"}
    )
    found = {t["organization_id"]: t for t in r.json()}
    assert found[org]["monthly_budget_usd"] == "1200.00"
    assert found[str(without)]["monthly_budget_usd"] is None


def test_a_replaced_invitation_leaves_its_own_entry_in_the_log(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    email = address()
    first = admin.post(ORG.format(org) + "/invitations", json={"emails": [email], "role_code": "analyst"})
    admin.post(ORG.format(org) + "/invitations", json={"emails": [email], "role_code": "auditor"})
    (reason,) = owner_row(
        services,
        database,
        "select reason from ops.audit_events where action = 'invitation.remove' and resource_id = %s",
        [first.json()["items"][0]["id"]],
    )
    assert reason == "Replaced by a new invitation"


def test_money_is_sent_as_plain_decimal_text() -> None:
    """The database sums numeric(20,10) as 0E-10 or 5.000E-7: the website reads only plain decimals."""
    from decimal import Decimal

    from llm_control.organizations import decimal_text

    assert decimal_text(Decimal("0E-10")) == "0.0000000000"
    assert decimal_text(Decimal("5.000E-7")) == "0.0000005000"
    assert decimal_text(Decimal("1000.00")) == "1000.00"
