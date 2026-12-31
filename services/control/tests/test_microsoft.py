"""Step 1.08: Microsoft company sign-in, against the stand-in for Microsoft. No real tenant is needed."""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from conftest import (
    Client,
    MicrosoftStandIn,
    Person,
    Services,
    address,
    app_code,
    confirmed,
    microsoft_settings,
    organization,
    owner_row,
    sign_in,
    with_app,
)
from llm_control.settings import ControlSettings
from llm_shared.settings import SettingsError, load

WEBSITE = "https://uae.example.com"
START = "/api/v1/auth/microsoft/start"

pytestmark = pytest.mark.services


@pytest.fixture
def ms(control: Client, microsoft: MicrosoftStandIn, tmp_path: Path) -> TestClient:
    """Control with Microsoft sign-in set up, against the stand-in."""
    return control(**microsoft_settings(microsoft, tmp_path / "microsoft"))


def approved_tenant(
    services: Services, database: tuple[str, Path], *, create_users: bool = True, **org: Any
) -> tuple[uuid.UUID, str]:
    """A made-up organization that approved a made-up tenant. Returns the organization and the tenant ID."""
    org_id = organization(services, database, **{"require_second_factor": False, **org})
    tenant = str(uuid.uuid4())
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.microsoft_tenants (organization_id, tenant_id, create_users_on_first_sign_in,"
            " approved_at) values (%s, %s, %s, now())",
            [org_id, tenant, create_users],
        )
    return org_id, tenant


def go(client: TestClient, url: str) -> Any:
    """The browser follows one redirect back to this website."""
    assert url.startswith(WEBSITE), url
    return client.get(url.removeprefix(WEBSITE), follow_redirects=False)


def start(client: TestClient, return_to: str | None = None) -> str:
    r = client.get(START, params={"return_to": return_to} if return_to else None, follow_redirects=False)
    assert r.status_code == 302, r.text
    return str(r.headers["location"])


def microsoft_sign_in(client: TestClient, microsoft: MicrosoftStandIn, person: Person, **broken: Any) -> str:
    """The whole trip: to Microsoft and back. Returns where the browser goes next."""
    r = go(client, microsoft.visit(start(client), person, **broken))
    assert r.status_code == 302, r.text
    return str(r.headers["location"])


def user_of(services: Services, database: tuple[str, Path], person: Person) -> uuid.UUID:
    (found,) = owner_row(
        services,
        database,
        "select user_id from identity.microsoft_identities where tenant_id = %s and object_id = %s",
        [person.tenant_id, person.object_id],
    )
    return uuid.UUID(str(found))


# Switched off unless set up -----------------------------------------------------------------------------------------


def test_without_settings_microsoft_sign_in_is_off_and_a_fresh_copy_still_works(control: Client) -> None:
    client = control()
    r = client.get(START, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == f"{WEBSITE}/sign-in#error=microsoft_not_set_up"


def test_microsoft_may_only_be_reached_at_an_address_the_region_allows(tmp_path: Path) -> None:
    from conftest import control_env, write_secret

    secret = write_secret(tmp_path, "microsoft", "made-up")
    base = {"MICROSOFT_CLIENT_ID": str(uuid.uuid4()), "MICROSOFT_CLIENT_SECRET_FILE": secret}
    load(ControlSettings, control_env(tmp_path / "ok", **base))  # login.microsoftonline.com is on the UAE list

    with pytest.raises(SettingsError) as outside:
        load(
            ControlSettings, control_env(tmp_path / "a", **base, MICROSOFT_SIGN_IN_ADDRESS="https://login.example.org")
        )
    assert "sign_in_hosts" in str(outside.value)

    with pytest.raises(SettingsError) as no_secret:
        load(ControlSettings, control_env(tmp_path / "b", MICROSOFT_CLIENT_ID=str(uuid.uuid4())))
    assert "MICROSOFT_CLIENT_SECRET_FILE" in str(no_secret.value)


def test_regions_other_than_the_uae_allow_no_sign_in_address_until_the_owner_approves_one() -> None:
    from llm_shared.region import load_region

    assert load_region("uae", None).sign_in_hosts == ["login.microsoftonline.com"]
    for name in ("eu", "india", "us"):
        assert load_region(name, None).sign_in_hosts == []


# Signing in ---------------------------------------------------------------------------------------------------------


def test_the_trip_to_microsoft_uses_pkce_a_state_and_a_nonce(ms: TestClient, microsoft: MicrosoftStandIn) -> None:
    url = urlsplit(start(ms))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) >= 43
    assert len(q["state"]) >= 32 and len(q["nonce"]) >= 32
    assert q["redirect_uri"] == f"{WEBSITE}/api/v1/auth/microsoft/callback"
    assert "code_verifier" not in q  # the secret half of PKCE never leaves the server
    assert ms.cookies.get("__Host-microsoft")


def test_first_sign_in_creates_the_person_in_the_organization(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    person = Person(tenant, name="Made-up Layla")
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"
    me = ms.get("/api/v1/me")
    assert me.status_code == 200, me.text
    assert me.json()["user"]["display_name"] == "Made-up Layla"

    user = user_of(services, database, person)
    method, status = owner_row(
        services,
        database,
        "select s.sign_in_method, m.status from identity.sessions s join tenancy.organization_members m"
        " on m.user_id = s.user_id where s.user_id = %s and m.organization_id = %s",
        [user, org],
    )
    assert (method, status) == ("microsoft", "active")
    (audits,) = owner_row(
        services,
        database,
        "select count(*) from ops.audit_events where resource_id = %s"
        " and action = 'account.microsoft_sign_in' and (after_value->>'first_sign_in')::boolean",
        [str(user)],
    )
    assert audits == 1  # one entry: the account is made and the person signed in, saved together


def test_return_to_stays_inside_this_website(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    for wanted, lands in (
        ("/reports?range=7d", "/reports?range=7d"),
        ("https://elsewhere.example/", "/"),
        ("//x", "/"),
    ):
        r = go(ms, microsoft.visit(start(ms, wanted), person))
        assert r.headers["location"] == WEBSITE + lands


def test_an_unknown_tenant_is_refused(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    approved_tenant(services, database)
    stranger = Person(str(uuid.uuid4()))
    assert microsoft_sign_in(ms, microsoft, stranger) == f"{WEBSITE}/sign-in#error=tenant_not_approved"
    assert ms.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param({"tampered": True}, id="a changed token"),
        pytest.param({"wrong_key": True}, id="signed with another key"),
        pytest.param({"changes": {"aud": str(uuid.uuid4())}}, id="for another application"),
        pytest.param({"changes": {"iss": "https://login.example.org/x/v2.0"}}, id="from another issuer"),
        pytest.param({"changes": {"nonce": "another"}}, id="for another sign-in"),
        pytest.param({"changes": {"exp": int(time.time()) - 600}}, id="run out"),
        pytest.param({"changes": {"oid": "not-an-id"}}, id="without an object ID"),
    ],
)
def test_a_token_that_is_not_right_is_refused(
    ms: TestClient,
    microsoft: MicrosoftStandIn,
    services: Services,
    database: tuple[str, Path],
    broken: dict[str, Any],
) -> None:
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    assert microsoft_sign_in(ms, microsoft, person, **broken) == f"{WEBSITE}/sign-in#error=microsoft_refused"
    assert ms.get("/api/v1/me").status_code == 401
    (found,) = owner_row(
        services,
        database,
        "select count(*) from identity.microsoft_identities where object_id = %s",
        [person.object_id],
    )
    assert found == 0


def test_a_token_from_another_tenant_cannot_pass_for_an_approved_one(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    """The issuer must name the token's own tenant, so tid cannot be swapped for an approved one."""
    _, tenant = approved_tenant(services, database)
    other = str(uuid.uuid4())
    person = Person(tenant)
    url = microsoft_sign_in(ms, microsoft, person, changes={"iss": f"{microsoft.base}/{other}/v2.0"})
    assert url == f"{WEBSITE}/sign-in#error=microsoft_refused"


def test_a_return_from_microsoft_works_once_and_only_in_the_browser_that_left(
    ms: TestClient,
    control: Client,
    microsoft: MicrosoftStandIn,
    services: Services,
    database: tuple[str, Path],
    tmp_path: Path,
) -> None:
    _, tenant = approved_tenant(services, database)
    back = microsoft.visit(start(ms), Person(tenant))

    other_browser = control(**microsoft_settings(microsoft, tmp_path / "other-browser"))
    assert go(other_browser, back).headers["location"] == f"{WEBSITE}/sign-in#error=sign_in_expired"
    assert other_browser.get("/api/v1/me").status_code == 401

    # The state was used up by the first try, even from the wrong browser.
    assert go(ms, back).headers["location"] == f"{WEBSITE}/sign-in#error=sign_in_expired"


def test_cancelling_at_microsoft_comes_back_without_a_session(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    url = urlsplit(start(ms))
    state = parse_qs(url.query)["state"][0]
    r = ms.get(
        "/api/v1/auth/microsoft/callback", params={"error": "access_denied", "state": state}, follow_redirects=False
    )
    assert r.headers["location"] == f"{WEBSITE}/sign-in#error=microsoft_cancelled"
    assert ms.get("/api/v1/me").status_code == 401


# People are known by tenant and object ID, never by email ----------------------------------------------------------


def test_the_same_email_with_another_object_id_is_another_person(
    ms: TestClient,
    control: Client,
    microsoft: MicrosoftStandIn,
    services: Services,
    database: tuple[str, Path],
    tmp_path: Path,
) -> None:
    _, tenant = approved_tenant(services, database)
    email = address()
    first, second = Person(tenant, email=email), Person(tenant, email=email)
    microsoft_sign_in(ms, microsoft, first)
    other = control(**microsoft_settings(microsoft, tmp_path / "other-browser"))
    microsoft_sign_in(other, microsoft, second)
    assert user_of(services, database, first) != user_of(services, database, second)
    assert ms.get("/api/v1/me").json()["user"]["id"] != other.get("/api/v1/me").json()["user"]["id"]


def test_a_password_account_with_the_same_email_is_never_joined(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database)
    email = address()
    confirmed(ms, services, email)
    (password_user,) = owner_row(
        services, database, "select user_id from identity.password_logins where login_email = %s", [email]
    )
    person = Person(tenant, email=email)
    microsoft_sign_in(ms, microsoft, person)
    assert user_of(services, database, person) != password_user


def test_without_creating_people_only_a_linked_account_signs_in(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database, create_users=False)
    person = Person(tenant)
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/sign-in#error=no_account"

    email = address()
    confirmed(ms, services, email)
    assert sign_in(ms, email).json() == {"status": "signed_in"}
    r = ms.post("/api/v1/me/microsoft-link")
    assert r.status_code == 200, r.text
    assert parse_qs(urlsplit(r.json()["address"]).query)["prompt"] == ["login"]  # Microsoft asks again
    assert go(ms, microsoft.visit(r.json()["address"], person)).headers["location"] == f"{WEBSITE}/account"

    ms.post("/api/v1/auth/sign-out")
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"
    (password_user,) = owner_row(
        services, database, "select user_id from identity.password_logins where login_email = %s", [email]
    )
    assert ms.get("/api/v1/me").json()["user"]["id"] == str(password_user)


def test_a_microsoft_account_cannot_be_linked_to_a_second_person(
    ms: TestClient,
    control: Client,
    microsoft: MicrosoftStandIn,
    services: Services,
    database: tuple[str, Path],
    tmp_path: Path,
) -> None:
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    microsoft_sign_in(control(**microsoft_settings(microsoft, tmp_path / "other-browser")), microsoft, person)

    email = address()
    confirmed(ms, services, email)
    sign_in(ms, email)
    address_at_microsoft = ms.post("/api/v1/me/microsoft-link").json()["address"]
    assert go(ms, microsoft.visit(address_at_microsoft, person)).headers["location"] == (
        f"{WEBSITE}/account#error=already_linked"
    )


def test_linking_needs_microsoft_set_up(control: Client, services: Services) -> None:
    client = control()
    email = address()
    confirmed(client, services, email)
    sign_in(client, email)
    r = client.post("/api/v1/me/microsoft-link")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "microsoft_not_set_up")


def test_a_suspended_person_cannot_sign_in_with_microsoft(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    microsoft_sign_in(ms, microsoft, person)
    ms.post("/api/v1/auth/sign-out")
    with services.connect(database[0]) as c:
        c.execute("update identity.users set status = 'suspended' where id = %s", [user_of(services, database, person)])
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/sign-in#error=account_suspended"


def test_a_suspended_organization_lets_no_one_in_through_its_tenant(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    with services.connect(database[0]) as c:
        c.execute("update tenancy.organizations set status = 'suspended' where id = %s", [org])
    assert microsoft_sign_in(ms, microsoft, Person(tenant)) == f"{WEBSITE}/sign-in#error=tenant_not_approved"


# Roles follow Entra ------------------------------------------------------------------------------------------------


def roles_of(services: Services, database: tuple[str, Path], org: uuid.UUID, user: uuid.UUID) -> set[tuple[str, bool]]:
    with services.connect(database[0]) as c:
        rows = c.execute(
            "select role_code, from_microsoft from tenancy.role_assignments"
            " where organization_id = %s and user_id = %s",
            [org, user],
        ).fetchall()
    return {(r[0], r[1]) for r in rows}


def test_roles_from_role_links_are_added_and_removed_but_given_roles_stay(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    with services.connect(database[0]) as c:
        for entra, role in (("Gateway.Analysts", "analyst"), ("Gateway.Auditors", "auditor")):
            c.execute(
                "insert into tenancy.microsoft_role_mappings (organization_id, tenant_id, entra_role, role_code)"
                " values (%s, %s, %s, %s)",
                [org, tenant, entra, role],
            )
    person = Person(tenant, roles=["Gateway.Analysts", "Gateway.Auditors", "Unlinked.Role"])
    microsoft_sign_in(ms, microsoft, person)
    user = user_of(services, database, person)
    assert roles_of(services, database, org, user) == {("analyst", True), ("auditor", True)}

    with services.connect(database[0]) as c:  # an administrator gives a role by hand
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, granted_by)"
            " values (%s, %s, 'finance_admin', %s)",
            [org, user, user],
        )
    ms.post("/api/v1/auth/sign-out")
    person.roles = ["Gateway.Analysts"]  # Entra took the auditor role away
    microsoft_sign_in(ms, microsoft, person)
    assert roles_of(services, database, org, user) == {("analyst", True), ("finance_admin", False)}
    (changed,) = owner_row(
        services,
        database,
        "select after_value->'roles' from ops.audit_events where action = 'account.microsoft_sign_in'"
        " and resource_id = %s order by position desc limit 1",
        [str(user)],
    )
    assert changed == {"added": [], "removed": ["auditor"]}


# The second step ---------------------------------------------------------------------------------------------------


def test_microsofts_own_second_step_counts_for_an_administrator(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database, require_second_factor=True)
    person = Person(tenant, amr=["pwd", "mfa"])
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"
    assert ms.patch("/api/v1/me", json={"display_name": "Made-up Omar"}).status_code == 200


def test_without_microsofts_second_step_someone_who_needs_one_must_set_it_up(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database, require_second_factor=True)
    microsoft_sign_in(ms, microsoft, Person(tenant, amr=["pwd"]))
    r = ms.patch("/api/v1/me", json={"display_name": "Made-up Omar"})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "second_step_setup_needed")


def test_with_an_app_here_a_microsoft_sign_in_without_its_second_step_asks_for_a_code(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database, require_second_factor=True)
    person = Person(tenant, amr=["pwd"])
    microsoft_sign_in(ms, microsoft, person)
    secret, _ = with_app(ms)
    ms.post("/api/v1/auth/sign-out")

    url = go(ms, microsoft.visit(start(ms, "/reports"), person)).headers["location"]
    assert url == f"{WEBSITE}/sign-in/second-step?return_to=/reports"
    assert ms.get("/api/v1/me").status_code == 401  # no session before the code
    r = ms.post("/api/v1/auth/second-factor", json={"code": app_code(secret, 1)})
    assert r.status_code == 204, r.text
    assert ms.patch("/api/v1/me", json={"display_name": "Made-up Omar"}).status_code == 200
    (method,) = owner_row(
        services,
        database,
        "select sign_in_method from identity.sessions where user_id = %s and ended_at is null"
        " order by created_at desc limit 1",
        [user_of(services, database, person)],
    )
    assert method == "microsoft"


# Company domains that sign in only with Microsoft ------------------------------------------------------------------


def test_a_proved_microsoft_only_domain_keeps_password_sign_in_away(
    ms: TestClient, services: Services, database: tuple[str, Path]
) -> None:
    domain = f"made-up-{uuid.uuid4().hex[:8]}.example"
    early = f"made-up-early@{domain}"
    confirmed(ms, services, early)  # signed up before the domain was kept for Microsoft
    owner = f"made-up-owner@{domain}"
    confirmed(ms, services, owner)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into identity.platform_owners (user_id)"
            " select user_id from identity.password_logins where login_email = %s",
            [owner],
        )
    org = organization(services, database, require_second_factor=False)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.organization_domains (organization_id, domain, require_microsoft, verified_at)"
            " values (%s, %s, true, null)",
            [org, domain],
        )
    assert sign_in(ms, early).json() == {"status": "signed_in"}  # not proved yet: nothing changes
    ms.post("/api/v1/auth/sign-out")

    with services.connect(database[0]) as c:
        c.execute("update tenancy.organization_domains set verified_at = now() where domain = %s", [domain])
    r = sign_in(ms, early)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "use_microsoft")
    r = ms.post(
        "/api/v1/auth/sign-up",
        json={"email": f"made-up-new@{domain}", "password": "quiet-mountain-lakes-at-dawn", "display_name": "Made-up"},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (403, "use_microsoft")
    # A wrong password learns nothing new: it is wrong, as for any address.
    assert sign_in(ms, early, "not-the-password-at-all").status_code == 401
    # Platform owners keep their password, so the region can be reached when Microsoft cannot.
    assert sign_in(ms, owner).status_code == 200


# Found by the review of step 1.08 -----------------------------------------------------------------------------------


def test_the_website_can_ask_whether_microsoft_is_set_up(control: Client, ms: TestClient) -> None:
    assert control().get("/api/v1/auth/methods").json() == {"microsoft": False, "email": True, "region": "uae"}
    assert ms.get("/api/v1/auth/methods").json() == {"microsoft": True, "email": True, "region": "uae"}


def test_what_a_microsoft_sign_in_changes_is_in_the_organizations_own_log(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.microsoft_role_mappings (organization_id, tenant_id, entra_role, role_code)"
            " values (%s, %s, 'Gateway.Admins', 'organization_admin')",
            [org, tenant],
        )
    person = Person(tenant, roles=["Gateway.Admins"], amr=["pwd", "mfa"])
    microsoft_sign_in(ms, microsoft, person)
    user = str(user_of(services, database, person))
    (actions,) = owner_row(
        services,
        database,
        "select array_agg(action order by position) from ops.audit_events"
        " where organization_id = %s and resource_id = %s",
        [org, user],
    )
    assert actions == ["account.microsoft_sign_in"]
    (roles,) = owner_row(
        services,
        database,
        "select after_value->'roles' from ops.audit_events where organization_id = %s and resource_id = %s"
        " and action = 'account.microsoft_sign_in'",
        [org, user],
    )
    assert roles == {"added": ["organization_admin"], "removed": []}


def test_a_hand_given_role_that_ran_out_does_not_block_the_same_role_from_microsoft(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    person = Person(tenant)
    microsoft_sign_in(ms, microsoft, person)
    user = user_of(services, database, person)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, granted_by, expires_at)"
            " values (%s, %s, 'analyst', %s, now() - interval '1 day')",
            [org, user, user],
        )
        c.execute(
            "insert into tenancy.microsoft_role_mappings (organization_id, tenant_id, entra_role, role_code)"
            " values (%s, %s, 'Gateway.Analysts', 'analyst')",
            [org, tenant],
        )
    ms.post("/api/v1/auth/sign-out")
    person.roles = ["Gateway.Analysts"]
    microsoft_sign_in(ms, microsoft, person)
    assert roles_of(services, database, org, user) == {("analyst", True)}
    assert ms.get(f"/api/v1/organizations/{org}/domains").status_code == 200  # the role works


def test_when_microsoft_refuses_the_code_no_one_is_signed_in(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database)
    url = microsoft_sign_in(ms, microsoft, Person(tenant), refuse_code=True)
    assert url == f"{WEBSITE}/sign-in#error=microsoft_refused"
    assert ms.get("/api/v1/me").status_code == 401


def test_without_an_email_address_from_microsoft_no_account_is_made(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    url = microsoft_sign_in(ms, microsoft, person, changes={"email": None, "preferred_username": None})
    assert url == f"{WEBSITE}/sign-in#error=microsoft_refused"
    (found,) = owner_row(
        services,
        database,
        "select count(*) from identity.microsoft_identities where object_id = %s",
        [person.object_id],
    )
    assert found == 0


def signed_in_with_password(client: TestClient, services: Services) -> str:
    email = address()
    confirmed(client, services, email)
    assert sign_in(client, email).json() == {"status": "signed_in"}
    return email


def test_linking_needs_a_tenant_that_an_organization_approved(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    signed_in_with_password(ms, services)
    stranger = Person(str(uuid.uuid4()))
    back = go(ms, microsoft.visit(ms.post("/api/v1/me/microsoft-link").json()["address"], stranger))
    assert back.headers["location"] == f"{WEBSITE}/account#error=tenant_not_approved"


def test_a_link_that_comes_back_after_signing_out_links_nothing(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    _, tenant = approved_tenant(services, database, create_users=False)
    signed_in_with_password(ms, services)
    leaving = ms.post("/api/v1/me/microsoft-link").json()["address"]
    ms.post("/api/v1/auth/sign-out")
    person = Person(tenant)
    assert go(ms, microsoft.visit(leaving, person)).headers["location"] == f"{WEBSITE}/sign-in#error=not_signed_in"
    (found,) = owner_row(
        services,
        database,
        "select count(*) from identity.microsoft_identities where object_id = %s",
        [person.object_id],
    )
    assert found == 0


def test_new_signing_keys_are_fetched_when_microsoft_changes_them(
    ms: TestClient,
    microsoft: MicrosoftStandIn,
    services: Services,
    database: tuple[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("llm_control.microsoft.KEYS_RETRY_SECONDS", 0)  # instead of waiting a minute
    _, tenant = approved_tenant(services, database)
    person = Person(tenant)
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"  # the keys of now are kept
    ms.post("/api/v1/auth/sign-out")
    microsoft.rotate()
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"


# Invitations for Microsoft accounts (step 1.09) ----------------------------------------------------------------------


def vouching_organization(
    services: Services, database: tuple[str, Path], *, create_users: bool, proved: bool = True
) -> tuple[uuid.UUID, str, str]:
    """An organization with an approved tenant and its own domain, proved or not. Returns it, the tenant, the domain."""
    org, tenant = approved_tenant(services, database, create_users=create_users)
    domain = f"made-up-{uuid.uuid4().hex[:8]}.example"
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.organization_domains (organization_id, domain, verified_at) values (%s, %s, %s)",
            [org, domain, datetime.now(UTC) if proved else None],
        )
    return org, tenant, domain


def invite_directly(services: Services, database: tuple[str, Path], org: uuid.UUID, email: str, role: str) -> str:
    """An invitation written straight into the database, as an administrator would make it. Returns its token."""
    from llm_control.invitations import invite

    class Tx:  # the calls that invite() makes, on a plain connection
        def __init__(self, c: Any) -> None:
            self.c = c

        def rows(self, q: str, p: Any) -> list[dict[str, Any]]:
            cur = self.c.execute(q, p)
            names = [d.name for d in cur.description]
            return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]

        def audit(self, *_: Any, **__: Any) -> None:
            pass  # nothing to replace here: the address is new

        def execute(self, q: str, p: Any) -> int:
            return int(self.c.execute(q, p).rowcount)

        def row(self, q: str, p: Any) -> dict[str, Any]:
            cur = self.c.execute(q, p)
            names = [d.name for d in cur.description]
            return dict(zip(names, cur.fetchone(), strict=True))

    with services.connect(database[0]) as c:
        (inviter,) = c.execute(
            "insert into identity.users (display_name, contact_email) values ('Lee', %s) returning id", [address()]
        ).fetchone() or (None,)
        _, found = invite(Tx(c), org, email, role, inviter)  # type: ignore[arg-type]
    return found


def test_an_invited_microsoft_person_comes_in_even_without_sign_up_at_first_sign_in(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant, domain = vouching_organization(services, database, create_users=False)
    person = Person(tenant, email=f"made-up-ana@{domain}")
    invite_directly(services, database, org, person.email, "auditor")
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"
    user = user_of(services, database, person)
    assert roles_of(services, database, org, user) == {("auditor", False)}
    # One entry for joining and one for signing in, both by the person: two things were kept, in one log.
    (written,) = owner_row(
        services,
        database,
        "select array_agg(action || ' ' || actor_kind || ' ' || coalesce(actor_id::text, '-') order by position)"
        " from ops.audit_events where organization_id = %s"
        " and action in ('invitation.accept', 'account.microsoft_sign_in')",
        [org],
    )
    assert written == [f"invitation.accept user {user}", f"account.microsoft_sign_in user {user}"]

    # Without an invitation, nobody else gets in.
    stranger = Person(tenant, email=f"made-up-omar@{domain}")
    ms.post("/api/v1/auth/sign-out")
    assert microsoft_sign_in(ms, microsoft, stranger) == f"{WEBSITE}/sign-in#error=no_account"


def test_an_invitation_at_an_unproved_domain_does_not_vouch_for_a_microsoft_address(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant, domain = vouching_organization(services, database, create_users=False, proved=False)
    person = Person(tenant, email=f"made-up-ana@{domain}")
    invite_directly(services, database, org, person.email, "auditor")
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/sign-in#error=no_account"


def test_a_microsoft_member_accepts_an_invitation_only_where_the_organization_vouches(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant, domain = vouching_organization(services, database, create_users=True)
    person = Person(tenant, email=f"made-up-ana@{domain}")
    assert microsoft_sign_in(ms, microsoft, person) == f"{WEBSITE}/"

    # Another organization cannot vouch for this address: it approved neither the tenant nor the domain.
    other = organization(services, database, require_second_factor=False)
    link = invite_directly(services, database, other, person.email, "analyst")
    r = ms.post("/api/v1/me/invitations/accept", json={"token": link})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "invitation_for_another_address")

    link = invite_directly(services, database, org, person.email, "security_admin")
    r = ms.post("/api/v1/me/invitations/accept", json={"token": link})
    assert r.status_code == 200, r.text
    assert ("security_admin", False) in roles_of(services, database, org, user_of(services, database, person))


def test_microsoft_never_takes_away_the_last_organization_admin(
    ms: TestClient, microsoft: MicrosoftStandIn, services: Services, database: tuple[str, Path]
) -> None:
    org, tenant = approved_tenant(services, database)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.microsoft_role_mappings (organization_id, tenant_id, entra_role, role_code)"
            " values (%s, %s, 'Gateway.Admins', 'organization_admin')",
            [org, tenant],
        )
    person = Person(tenant, roles=["Gateway.Admins"], amr=["pwd", "mfa"])
    microsoft_sign_in(ms, microsoft, person)
    ms.post("/api/v1/auth/sign-out")
    person.roles = []
    microsoft_sign_in(ms, microsoft, person)
    assert roles_of(services, database, org, user_of(services, database, person)) == {("organization_admin", True)}
