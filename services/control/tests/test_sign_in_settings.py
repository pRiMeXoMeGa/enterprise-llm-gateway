"""Step 1.08: an organization's company domains, Microsoft tenants and role links, and who may change them."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import Client, Services, address, confirmed, member, organization, owner_row, sign_in, with_app

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"


def admin(
    control: Client, services: Services, database: tuple[str, Path], org: uuid.UUID, role: str = "organization_admin"
) -> TestClient:
    """A signed-in member of the organization with one role, and an app, so sensitive changes work at once."""
    client = control()
    email = address()
    confirmed(client, services, email)
    member(services, database, org, email, role)
    assert sign_in(client, email).json() == {"status": "signed_in"}
    with_app(client)  # switching the app on counts as "confirm it is you" for 10 minutes
    return client


def new_org(services: Services, database: tuple[str, Path]) -> uuid.UUID:
    return organization(services, database, require_second_factor=False)


def made_up_domain() -> str:
    return f"made-up-{uuid.uuid4().hex[:8]}.example"


@pytest.fixture
def dns(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """A stand-in for DNS: the TXT records that tests publish."""
    published: dict[str, list[str]] = {}

    async def txt_records(name: str) -> list[str]:
        return published.get(name, [])

    monkeypatch.setattr("llm_control.domain_proof.txt_records", txt_records)
    return published


# Domains -----------------------------------------------------------------------------------------------------------


def test_a_domain_counts_once_its_dns_record_is_published(
    control: Client, services: Services, database: tuple[str, Path], dns: dict[str, list[str]]
) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    domain = made_up_domain()
    r = client.post(ORG.format(org) + "/domains", json={"domain": f" {domain.upper()}. ", "require_microsoft": True})
    assert r.status_code == 201, r.text
    record = r.json()
    assert record["domain"] == domain and record["verified_at"] is None
    assert record["dns_record"]["type"] == "TXT" and record["dns_record"]["name"] == f"_llm-gateway.{domain}"
    assert r.headers["etag"] == record["etag"]

    verify = ORG.format(org) + f"/domains/{domain}/verify"
    r = client.post(verify)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "dns_record_not_found")
    dns[record["dns_record"]["name"]] = ["something-else", record["dns_record"]["value"]]
    r = client.post(verify)
    assert r.status_code == 200, r.text
    assert r.json()["verified_at"] is not None

    listed = client.get(ORG.format(org) + "/domains").json()
    assert [d["domain"] for d in listed["items"]] == [domain] and listed["next_cursor"] is None


def test_another_organizations_proof_does_not_work_here(
    control: Client, services: Services, database: tuple[str, Path], dns: dict[str, list[str]]
) -> None:
    """The record's value belongs to one organization and one domain, so it cannot be copied."""
    first, second = new_org(services, database), new_org(services, database)
    a = admin(control, services, database, first)
    domain = made_up_domain()
    created = a.post(ORG.format(first) + "/domains", json={"domain": domain}).json()
    a.delete(ORG.format(first) + f"/domains/{domain}")
    b = admin(control, services, database, second)
    mine = b.post(ORG.format(second) + "/domains", json={"domain": domain}).json()
    assert mine["dns_record"]["value"] != created["dns_record"]["value"]
    dns[created["dns_record"]["name"]] = [created["dns_record"]["value"]]
    assert b.post(ORG.format(second) + f"/domains/{domain}/verify").status_code == 409


def test_a_domain_belongs_to_one_organization(control: Client, services: Services, database: tuple[str, Path]) -> None:
    first, second = new_org(services, database), new_org(services, database)
    domain = made_up_domain()
    assert (
        admin(control, services, database, first)
        .post(ORG.format(first) + "/domains", json={"domain": domain})
        .status_code
        == 201
    )
    b = admin(control, services, database, second)
    r = b.post(ORG.format(second) + "/domains", json={"domain": domain})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "domain_taken")
    r = b.post(ORG.format(second) + "/domains", json={"domain": "https://example.com/"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "domain_not_valid")


def test_changing_a_domain_needs_the_etag_and_a_new_name_must_be_proved_again(
    control: Client, services: Services, database: tuple[str, Path], dns: dict[str, list[str]]
) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    domain = made_up_domain()
    created = client.post(ORG.format(org) + "/domains", json={"domain": domain}).json()
    dns[created["dns_record"]["name"]] = [created["dns_record"]["value"]]
    proved = client.post(ORG.format(org) + f"/domains/{domain}/verify").json()
    path = ORG.format(org) + f"/domains/{domain}"

    r = client.patch(path, json={"require_microsoft": True})
    assert (r.status_code, r.json()["error"]["code"]) == (428, "if_match_required")
    r = client.patch(path, json={"require_microsoft": True}, headers={"If-Match": created["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (412, "changed_by_someone_else")  # verified since
    r = client.patch(path, json={"require_microsoft": True}, headers={"If-Match": proved["etag"]})
    assert r.status_code == 200, r.text
    assert r.json()["require_microsoft"] is True and r.json()["verified_at"] is not None

    renamed = made_up_domain()
    r = client.patch(path, json={"domain": renamed}, headers={"If-Match": r.json()["etag"]})
    assert r.status_code == 200, r.text
    assert r.json()["domain"] == renamed and r.json()["verified_at"] is None
    assert client.patch(path, json={}, headers={"If-Match": r.json()["etag"]}).status_code == 422


def test_removing_a_domain_is_in_the_audit_log(control: Client, services: Services, database: tuple[str, Path]) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    domain = made_up_domain()
    client.post(ORG.format(org) + "/domains", json={"domain": domain})
    assert client.delete(ORG.format(org) + f"/domains/{domain}").status_code == 204
    assert client.delete(ORG.format(org) + f"/domains/{domain}").status_code == 404
    (actions,) = owner_row(
        services,
        database,
        "select array_agg(action order by position) from ops.audit_events"
        " where organization_id = %s and resource_id = %s",
        [org, domain],
    )
    assert actions == ["domain.create", "domain.remove"]


# Microsoft tenants and role links ----------------------------------------------------------------------------------


def test_a_tenant_is_approved_by_the_person_who_adds_it(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    tenant = str(uuid.uuid4())
    r = client.post(ORG.format(org) + "/microsoft-tenants", json={"tenant_id": tenant})
    assert r.status_code == 201, r.text
    me = client.get("/api/v1/me").json()["user"]["id"]
    assert r.json()["approved_by"] == me and r.json()["approved_at"] is not None
    assert r.json()["create_users_on_first_sign_in"] is True

    path = ORG.format(org) + f"/microsoft-tenants/{tenant}"
    r = client.patch(path, json={"create_users_on_first_sign_in": False}, headers={"If-Match": r.json()["etag"]})
    assert r.status_code == 200 and r.json()["create_users_on_first_sign_in"] is False
    listed = client.get(ORG.format(org) + "/microsoft-tenants").json()["items"]
    assert [t["tenant_id"] for t in listed] == [tenant]

    # Another organization cannot take the same tenant: it belongs to one organization in the whole region.
    other_org = new_org(services, database)
    other_admin = admin(control, services, database, other_org)
    r = other_admin.post(ORG.format(other_org) + "/microsoft-tenants", json={"tenant_id": tenant})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "tenant_taken")


def test_role_links_give_only_roles_for_the_whole_organization(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    tenant = str(uuid.uuid4())
    client.post(ORG.format(org) + "/microsoft-tenants", json={"tenant_id": tenant})
    roles = ORG.format(org) + "/microsoft-roles"

    for role in ("platform_owner", "developer", "prompt_reader", "no_such_role"):
        r = client.put(roles, json=[{"tenant_id": tenant, "entra_role": "Gateway.Users", "role_code": role}])
        assert (r.status_code, r.json()["error"]["code"]) == (422, "role_not_linkable"), role
    r = client.put(
        roles, json=[{"tenant_id": str(uuid.uuid4()), "entra_role": "Gateway.Users", "role_code": "analyst"}]
    )
    assert (r.status_code, r.json()["error"]["code"]) == (422, "tenant_not_added")

    links = [
        {"tenant_id": tenant, "entra_role": "Gateway.Admins", "role_code": "organization_admin"},
        {"tenant_id": tenant, "entra_role": "Gateway.Analysts", "role_code": "analyst"},
        {"tenant_id": tenant, "entra_role": "Gateway.Analysts", "role_code": "analyst"},  # twice counts once
    ]
    assert client.put(roles, json=links).status_code == 204
    shown = client.get(roles, params={"limit": 1}).json()
    assert len(shown["items"]) == 1 and shown["next_cursor"] is not None
    rest = client.get(roles, params={"limit": 5, "cursor": shown["next_cursor"]}).json()
    assert {(x["entra_role"], x["role_code"]) for x in shown["items"] + rest["items"]} == {
        ("Gateway.Admins", "organization_admin"),
        ("Gateway.Analysts", "analyst"),
    }
    assert client.put(roles, json=[]).status_code == 204
    assert client.get(roles).json()["items"] == []


def test_removing_a_tenant_removes_its_role_links(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    client = admin(control, services, database, org)
    tenant = str(uuid.uuid4())
    created = client.post(ORG.format(org) + "/microsoft-tenants", json={"tenant_id": tenant}).json()
    link = [{"tenant_id": tenant, "entra_role": "Gateway.Analysts", "role_code": "analyst"}]
    client.put(ORG.format(org) + "/microsoft-roles", json=link)
    path = ORG.format(org) + f"/microsoft-tenants/{tenant}"
    r = client.patch(path, json={"tenant_id": str(uuid.uuid4())}, headers={"If-Match": created["etag"]})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "tenant_in_use")
    assert client.delete(path).status_code == 204
    assert client.get(ORG.format(org) + "/microsoft-roles").json()["items"] == []


# Who may see and change them ---------------------------------------------------------------------------------------


def test_reading_needs_organization_read_and_changing_needs_sign_in_manage(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    analyst = admin(control, services, database, org, "analyst")
    assert analyst.get(ORG.format(org) + "/domains").status_code == 200
    r = analyst.post(ORG.format(org) + "/domains", json={"domain": made_up_domain()})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_allowed")
    r = analyst.put(ORG.format(org) + "/microsoft-roles", json=[])
    assert r.status_code == 403


def test_a_sensitive_change_asks_for_a_recent_code(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    client = control()
    email = address()
    confirmed(client, services, email)
    member(services, database, org, email, "organization_admin")
    sign_in(client, email)
    with_app(client)
    with services.connect(database[0]) as c:
        c.execute(
            "update identity.sessions set second_factor_at = now() - interval '11 minutes' where user_id ="
            " (select user_id from identity.password_logins where login_email = %s)",
            [email],
        )
    r = client.post(ORG.format(org) + "/microsoft-tenants", json={"tenant_id": str(uuid.uuid4())})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "confirm_it_is_you")
    assert client.get(ORG.format(org) + "/microsoft-tenants").status_code == 200  # reading asks for nothing


def test_a_platform_owner_may_manage_any_organization(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    client = control()
    email = address()
    confirmed(client, services, email)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into identity.platform_owners (user_id)"
            " select user_id from identity.password_logins where login_email = %s",
            [email],
        )
    sign_in(client, email)
    with_app(client)
    assert client.post(ORG.format(org) + "/microsoft-tenants", json={"tenant_id": str(uuid.uuid4())}).status_code == 201


def test_customer_a_cannot_reach_customer_bs_sign_in_settings(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    """Every operation of this step, by an administrator of A against B: each one looks like nothing is there."""
    a, b = new_org(services, database), new_org(services, database)
    b_admin = admin(control, services, database, b)
    domain, tenant = made_up_domain(), str(uuid.uuid4())
    created_domain = b_admin.post(ORG.format(b) + "/domains", json={"domain": domain}).json()
    created_tenant = b_admin.post(ORG.format(b) + "/microsoft-tenants", json={"tenant_id": tenant}).json()
    link = [{"tenant_id": tenant, "entra_role": "Gateway.Admins", "role_code": "organization_admin"}]
    assert b_admin.put(ORG.format(b) + "/microsoft-roles", json=link).status_code == 204

    a_admin = admin(control, services, database, a)
    base = ORG.format(b)
    tries: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/domains", {}),
        ("POST", "/domains", {"json": {"domain": made_up_domain()}}),
        (
            "PATCH",
            f"/domains/{domain}",
            {"json": {"require_microsoft": True}, "headers": {"If-Match": created_domain["etag"]}},
        ),
        ("POST", f"/domains/{domain}/verify", {}),
        ("DELETE", f"/domains/{domain}", {}),
        ("GET", "/microsoft-tenants", {}),
        ("POST", "/microsoft-tenants", {"json": {"tenant_id": str(uuid.uuid4())}}),
        (
            "PATCH",
            f"/microsoft-tenants/{tenant}",
            {"json": {"create_users_on_first_sign_in": False}, "headers": {"If-Match": created_tenant["etag"]}},
        ),
        ("DELETE", f"/microsoft-tenants/{tenant}", {}),
        ("GET", "/microsoft-roles", {}),
        ("PUT", "/microsoft-roles", {"json": []}),
    ]
    for method, path, extra in tries:
        r = a_admin.request(method, base + path, **extra)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found"), (method, path)

    # Asking for A's own records does not show B's either.
    assert a_admin.get(ORG.format(a) + "/domains").json()["items"] == []
    assert a_admin.get(ORG.format(a) + "/microsoft-roles").json()["items"] == []
    r = a_admin.delete(ORG.format(a) + f"/domains/{domain}")
    assert r.status_code == 404
    r = a_admin.delete(ORG.format(a) + f"/microsoft-tenants/{tenant}")
    assert r.status_code == 404
    # Nothing of B changed.
    assert [x["domain"] for x in b_admin.get(base + "/domains").json()["items"]] == [domain]
    assert len(b_admin.get(base + "/microsoft-roles").json()["items"]) == 1
    assert b_admin.get(base + "/microsoft-tenants").json()["items"][0]["create_users_on_first_sign_in"] is True
