"""Step 1.11, done when: a test goes through all operations and finds an entry for each change.

One story through the whole product, in a new, empty copy: first setup, a customer, its people, projects, sign-in
settings and Microsoft sign-in, and the end of each. Every operation that changes something is called at least once,
and each call must leave exactly one new audit entry. A new operation that changes something fails this test until
the story calls it.
"""

import re
import secrets
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr

from conftest import (
    GOOD,
    NEW,
    Client,
    MicrosoftStandIn,
    OpenAIStandIn,
    Person,
    Services,
    TestModelServer,
    address,
    api_routes,
    app_code,
    app_secret,
    control_env,
    login_env,
    mails,
    microsoft_settings,
    migrated,
    owner_row,
    token,
    trial_region,
    vault,
)

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"
WEBSITE = "https://uae.example.com"

# Operations that keep nothing themselves, and why. Each starts or checks a trip that another operation finishes.
NOT_A_CHANGE = {
    "startMicrosoftSignIn": "only remembers the trip to Microsoft for 10 minutes; finishMicrosoftSignIn saves it",
    "createMicrosoftTenant": "starts the trip to Microsoft; finishMicrosoftSignIn saves the approval",
    "linkMicrosoft": "starts the trip to Microsoft; finishMicrosoftSignIn saves the link",
    "openSetupLink": "only checks the link; createFirstOwner uses it up",
    "discoverModels": "only asks the account which models it offers, and compares; nothing is kept",
    "estimateCost": "only calculates a cost; nothing is kept",
}
# Reading operations that still change something: the return from Microsoft and the trip to it.
CHANGING_READS = {"finishMicrosoftSignIn", "startMicrosoftSignIn"}


@pytest.fixture
def database(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    """An empty, up-to-date copy for this test alone, so first setup can be done in it."""
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name, migrated(services, name, tmp_path_factory.mktemp("logins"))
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


class Ledger:
    """Counts the audit entries that each call leaves, in every log of the region."""

    def __init__(self, services: Services, database: tuple[str, Path]) -> None:
        self.services, self.database = services, database
        self.seen: set[str] = set()

    def total(self) -> int:
        # Publishing settings follows a change in the background with entries of its own, checked in
        # test_publishing.py. They are not the call's own entries, so they are not counted here.
        (n,) = owner_row(
            self.services,
            self.database,
            "select count(*) from ops.audit_events where not (actor_kind = 'system' and action = 'settings.publish')",
            [],
        )
        return int(n)

    def do(self, name: str, call: Callable[[], Any], entries: int = 1) -> Any:
        """Makes the call and checks how many entries it left: one, unless the story says why not."""
        before = self.total()
        r = call()
        assert r.status_code in (200, 201, 202, 204, 302), (name, r.status_code, r.text)
        assert (name, self.total() - before) == (name, 0 if name in NOT_A_CHANGE else entries)
        self.seen.add(name)
        return r


def mail_token(services: Services, to: str, word: str) -> str:
    found = [m for m in mails(services, to) if word in m]
    assert found, (to, word)
    return token(found[-1])


def back_from_microsoft(
    client: TestClient, microsoft: MicrosoftStandIn, address_at_microsoft: str, person: Person
) -> Callable[[], Any]:
    back = microsoft.visit(address_at_microsoft, person)
    assert back.startswith(WEBSITE), back
    return lambda: client.get(back.removeprefix(WEBSITE), follow_redirects=False)


def test_done_when_every_operation_that_changes_something_leaves_exactly_one_entry(
    control: Client,
    services: Services,
    database: tuple[str, Path],
    tmp_path: Path,
    microsoft: MicrosoftStandIn,
    openai: OpenAIStandIn,
    test_model: TestModelServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from llm_control.settings import ControlSettings
    from llm_control.setup_link import main
    from llm_shared.region import load_region
    from llm_shared.settings import load

    published: dict[str, list[str]] = {}

    async def txt_records(name: str) -> list[str]:
        return published.get(name, [])

    monkeypatch.setattr("llm_control.domain_proof.txt_records", txt_records)
    folder = tmp_path / "audit-fingerprints"
    folder.mkdir()
    settings = {**microsoft_settings(microsoft, tmp_path / "microsoft"), "AUDIT_FINGERPRINT_FOLDER": str(folder)}

    def client() -> TestClient:
        return control(**settings)

    log = Ledger(services, database)

    # First setup ---------------------------------------------------------------------------------------------------
    name, logins = database
    env = control_env(
        tmp_path / "command", **login_env(services, name), SIGN_IN_DATABASE_PASSWORD_FILE=str(logins / "app_sign_in")
    )
    assert main(load(ControlSettings, env)) == 0
    found = re.search(r"https://uae\.example\.com/setup#token=([A-Za-z0-9_-]+)", capsys.readouterr().out)
    assert found is not None
    link = found.group(1)
    owner = client()
    log.do("openSetupLink", lambda: owner.post("/api/v1/setup/open", json={"token": link}))
    owner_email = address()
    log.do(
        "createFirstOwner",
        lambda: owner.post(
            "/api/v1/setup/owner",
            json={"token": link, "display_name": "Layla", "email": owner_email, "password": GOOD},
        ),
    )

    def add_app(who: TestClient) -> tuple[bytes, list[str], str]:
        r = log.do(
            "addSecondFactor",
            lambda: who.post("/api/v1/me/second-factors", json={"kind": "authenticator", "label": "Phone"}),
        )
        secret = app_secret(r.json()["setup_address"])
        factor = r.json()["id"]
        log.do(
            "confirmNewSecondFactor",
            lambda: who.post(f"/api/v1/me/second-factors/{factor}/confirm", json={"code": app_code(secret)}),
        )
        return secret, r.json()["recovery_codes"], factor

    add_app(owner)
    log.do(
        "createEmergencyAccount",
        lambda: owner.post("/api/v1/setup/emergency-account", json={"display_name": "Omar", "email": address()}),
    )

    # The region and a customer -------------------------------------------------------------------------------------
    location = load_region("uae", None).approved_locations[0].code
    log.do("createLocation", lambda: owner.post("/api/v1/region/locations", json={"code": location}))
    admin_email = address()
    made = log.do(
        "createOrganization",
        lambda: owner.post(
            "/api/v1/region/organizations",
            json={"name": "Contoso", "slug": "contoso-" + uuid.uuid4().hex[:8], "first_admin_email": admin_email},
        ),
    )
    org = made.json()["id"]
    o = ORG.format(org)

    admin = client()
    invited = mail_token(services, admin_email, "invited")
    log.do(
        "signUp",
        lambda: admin.post(
            "/api/v1/auth/sign-up",
            json={"email": admin_email, "password": GOOD, "display_name": "Lee", "invitation_token": invited},
        ),
    )
    # The address is confirmed in the region's log, and the person joins in the organization's own log.
    log.do(
        "verifyEmail",
        lambda: admin.post("/api/v1/auth/verify-email", json={"token": mail_token(services, admin_email, "verify")}),
        entries=2,
    )
    log.do("signIn", lambda: admin.post("/api/v1/auth/sign-in", json={"email": admin_email, "password": GOOD}))
    secret, recovery, _ = add_app(admin)
    log.do("signOut", lambda: admin.post("/api/v1/auth/sign-out"))
    log.do("signIn", lambda: admin.post("/api/v1/auth/sign-in", json={"email": admin_email, "password": GOOD}))
    log.do("finishSecondFactor", lambda: admin.post("/api/v1/auth/second-factor", json={"code": app_code(secret, 1)}))
    log.do("confirmSecondFactor", lambda: admin.post("/api/v1/me/confirm", json={"code": recovery[0]}))
    log.do("refreshSession", lambda: admin.post("/api/v1/auth/refresh"))
    log.do("changeMe", lambda: admin.patch("/api/v1/me", json={"display_name": "Lee Chen"}))

    # The customer's settings -----------------------------------------------------------------------------------------
    etag = admin.get(o).headers["etag"]
    log.do(
        "changeOrganization",
        lambda: admin.patch(
            o, json={"name": "Contoso Ltd", "require_second_factor": False}, headers={"If-Match": etag}
        ),
    )
    domain = f"made-up-{uuid.uuid4().hex[:8]}.example"
    record = log.do("createDomain", lambda: admin.post(o + "/domains", json={"domain": domain})).json()
    published[record["dns_record"]["name"]] = [record["dns_record"]["value"]]
    proved = log.do("verifyDomain", lambda: admin.post(o + f"/domains/{domain}/verify")).json()
    log.do(
        "changeDomain",
        lambda: admin.patch(
            o + f"/domains/{domain}", json={"require_microsoft": True}, headers={"If-Match": proved["etag"]}
        ),
    )
    tenant = str(uuid.uuid4())
    trip = log.do("createMicrosoftTenant", lambda: admin.post(o + "/microsoft-tenants", json={}))
    log.do("finishMicrosoftSignIn", back_from_microsoft(admin, microsoft, trip.json()["address"], Person(tenant)))
    approved = next(t for t in admin.get(o + "/microsoft-tenants").json()["items"] if t["tenant_id"] == tenant)
    log.do(
        "changeMicrosoftTenant",
        lambda: admin.patch(
            o + f"/microsoft-tenants/{tenant}",
            json={"create_users_on_first_sign_in": True},
            headers={"If-Match": approved["etag"]},
        ),
    )
    links = [{"tenant_id": tenant, "entra_role": "Gateway.Analysts", "role_code": "analyst"}]
    log.do("replaceMicrosoftRoles", lambda: admin.put(o + "/microsoft-roles", json=links))

    # People ----------------------------------------------------------------------------------------------------------
    person_email = address()
    log.do(
        "createInvitation",
        lambda: admin.post(o + "/invitations", json={"emails": [person_email], "role_code": "analyst"}),
    )
    spare = log.do(
        "createInvitation", lambda: admin.post(o + "/invitations", json={"emails": [address()], "role_code": "analyst"})
    )
    log.do("removeInvitation", lambda: admin.delete(o + f"/invitations/{spare.json()['items'][0]['id']}"))
    person = client()
    log.do(
        "signUp",
        lambda: person.post(
            "/api/v1/auth/sign-up", json={"email": person_email, "password": GOOD, "display_name": "Ann"}
        ),
    )
    log.do(
        "verifyEmail",
        lambda: person.post("/api/v1/auth/verify-email", json={"token": mail_token(services, person_email, "verify")}),
    )
    log.do("signIn", lambda: person.post("/api/v1/auth/sign-in", json={"email": person_email, "password": GOOD}))
    log.do(
        "acceptInvitation",
        lambda: person.post(
            "/api/v1/me/invitations/accept", json={"token": mail_token(services, person_email, "invited")}
        ),
    )
    user = person.get("/api/v1/me").json()["user"]["id"]
    role = log.do(
        "createRoleAssignment",
        lambda: admin.post(o + "/role-assignments", json={"user_id": user, "role_code": "auditor"}),
    )
    log.do("removeRoleAssignment", lambda: admin.delete(o + f"/role-assignments/{role.json()['id']}"))
    etag = admin.get(o + f"/members/{user}").headers["etag"]
    # A suspension also ends the person's sessions everywhere: a second change, saved apart with its own entry.
    suspended = log.do(
        "changeMember",
        lambda: admin.patch(o + f"/members/{user}", json={"status": "suspended"}, headers={"If-Match": etag}),
        entries=2,
    )
    log.do(
        "changeMember",
        lambda: admin.patch(
            o + f"/members/{user}", json={"status": "active"}, headers={"If-Match": suspended.headers["etag"]}
        ),
    )
    log.do("endMemberSessions", lambda: admin.post(o + f"/members/{user}/end-sessions"))

    # Projects --------------------------------------------------------------------------------------------------------
    me = admin.get("/api/v1/me").json()["user"]["id"]
    project = log.do("createProject", lambda: admin.post(o + "/projects", json={"name": "Search", "owner_id": me}))
    log.do(
        "changeProject",
        lambda: admin.patch(
            o + f"/projects/{project.json()['id']}",
            json={"cost_centre": "CC-1"},
            headers={"If-Match": project.headers["etag"]},
        ),
    )
    team = log.do(
        "createTeam", lambda: admin.post(o + "/teams", json={"project_id": project.json()["id"], "name": "Maps"})
    )
    t = o + f"/teams/{team.json()['id']}"
    log.do(
        "changeTeam",
        lambda: admin.patch(t, json={"name": "Maps and places"}, headers={"If-Match": team.headers["etag"]}),
    )
    log.do("replaceTeamMembers", lambda: admin.put(t + "/members", json=[{"user_id": me, "is_lead": True}]))
    log.do("removeTeam", lambda: admin.delete(t))
    account = log.do(
        "createServiceAccount",
        lambda: admin.post(
            o + "/service-accounts", json={"project_id": project.json()["id"], "name": "batch", "owner_id": me}
        ),
    )
    s = o + f"/service-accounts/{account.json()['id']}"
    log.do(
        "changeServiceAccount",
        lambda: admin.patch(s, json={"name": "nightly"}, headers={"If-Match": account.headers["etag"]}),
    )
    workload = log.do(
        "createWorkloadIdentity",
        lambda: admin.post(s + "/workload-identities", json={"issuer": "https://sts.example.com", "subject": "app-1"}),
    )
    log.do("removeWorkloadIdentity", lambda: admin.delete(s + f"/workload-identities/{workload.json()['id']}"))
    log.do("removeServiceAccount", lambda: admin.delete(s))
    # API keys: made, replaced (the new key and the replacement each leave one entry), revoked.
    key = log.do(
        "createApiKey",
        lambda: admin.post(
            o + "/api-keys",
            json={
                "project_id": project.json()["id"],
                "name": "Billing job",
                "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            },
        ),
    )
    k = o + f"/api-keys/{key.json()['record']['id']}"
    newer = log.do("rotateApiKey", lambda: admin.post(k + "/rotate", json={"overlap_hours": 1}), entries=2)
    log.do("revokeApiKey", lambda: admin.delete(o + f"/api-keys/{newer.json()['record']['id']}"))
    # Providers -------------------------------------------------------------------------------------------------------
    first, second, earlier = (f"made-up-key-{secrets.token_hex(12)}" for _ in range(3))
    openai.keys.update({first, second, earlier})
    providers = admin.get(o + "/providers", params={"limit": 100}).json()["items"]
    own = next(p["id"] for p in providers if p["code"] == "own-server")
    sub = log.do(
        "createSubscription", lambda: admin.post(o + "/subscriptions", json={"provider_id": own, "name": "Ours"})
    )
    p = o + f"/subscriptions/{sub.json()['id']}"
    log.do(
        "changeSubscription",
        lambda: admin.patch(p, json={"name": "Our servers"}, headers={"If-Match": sub.json()["etag"]}),
    )
    made = log.do(
        "createAccount",
        lambda: admin.post(
            o + "/accounts",
            json={
                "subscription_id": sub.json()["id"],
                "name": "Main",
                "connection_type": "openai_compatible",
                "is_self_hosted": True,
                "endpoint_host": openai.host,
                "base_path": "/v1",
                "owner_id": me,
                "secret": first,
            },
        ),
    )
    a = o + f"/accounts/{made.json()['id']}"
    log.do(
        "changeAccount",
        lambda: admin.patch(a, json={"name": "Main server"}, headers={"If-Match": made.headers["etag"]}),
    )
    log.do("testAccount", lambda: admin.post(a + "/test"))
    log.do("saveCredential", lambda: admin.post(a + "/credentials", json={"secret": second}))
    # An earlier secret that the person, not the admin, saved: only someone else may return to it.
    ref = vault(tmp_path, writable=True).put(f"provider-account-{made.json()['id']}", SecretStr(earlier))
    (previous,) = owner_row(
        services,
        database,
        "insert into gateway.credential_versions (organization_id, account_id, vault_ref, status, replaced_at,"
        " created_by) values (%s, %s, %s, 'previous', now(), %s) returning id",
        [org, made.json()["id"], str(ref), user],
    )
    log.do(
        "restoreCredential",
        lambda: admin.post(a + f"/credentials/{previous}/restore", json={"reason": "The newer key was withdrawn"}),
    )
    log.do("removeAccount", lambda: admin.delete(a))
    log.do("removeSubscription", lambda: admin.delete(p))

    # Models ----------------------------------------------------------------------------------------------------------
    trial_region(services, database)
    region = "/api/v1/region"
    chat = next(m for m in admin.get("/api/v1/models", params={"search": "test-chat"}).json()["items"])
    lab = log.do(
        "createProvider", lambda: owner.post(region + "/providers", json={"code": "made-up-lab", "name": "Lab"})
    )
    log.do(
        "changeProvider",
        lambda: owner.patch(
            region + f"/providers/{lab.json()['id']}",
            json={"name": "Made-up lab"},
            headers={"If-Match": lab.json()["etag"]},
        ),
    )
    test_provider = next(x["id"] for x in providers if x["code"] == "test-model")
    small = log.do(
        "addCatalogModel",
        lambda: owner.post(
            region + "/models",
            json={"provider_id": test_provider, "name": "test-small", "made_by": "Test model", "kind": "chat"},
        ),
    ).json()
    log.do(
        "changeCatalogModel",
        lambda: owner.patch(
            region + f"/models/{small['id']}", json={"lifecycle": "available"}, headers={"If-Match": small["etag"]}
        ),
    )
    log.do(
        "setCapabilities",
        lambda: owner.post(region + f"/models/{small['id']}/capabilities", json={"context_tokens": 32000}),
    )
    log.do(
        "replaceOrganizationModels",
        lambda: owner.put(region + f"/organizations/{org}/models", json=[chat["id"], small["id"]]),
    )
    sub = log.do(
        "createSubscription",
        lambda: admin.post(o + "/subscriptions", json={"provider_id": test_provider, "name": "Test model"}),
    )
    made = log.do(
        "createAccount",
        lambda: admin.post(
            o + "/accounts",
            json={
                "subscription_id": sub.json()["id"],
                "name": "Test model",
                "connection_type": "test_model",
                "sign_in_method": "private_network",
                "is_self_hosted": True,
                "plain_http": True,
                "endpoint_host": test_model.host,
                "base_path": "/v1",
                "owner_id": me,
            },
        ),
    )
    log.do("discoverModels", lambda: admin.post(o + f"/accounts/{made.json()['id']}/discover"))
    deployment = log.do(
        "createDeployment",
        lambda: admin.post(
            o + "/deployments",
            json={
                "account_id": made.json()["id"],
                "model_id": small["id"],
                "provider_model_name": "test-small",
                "accepts_formats": ["chat_completions"],
                "processing_location": "this-computer",
            },
        ),
    )
    d = o + f"/deployments/{deployment.json()['id']}"
    log.do("testAbilities", lambda: admin.post(d + "/ability-tests"))
    # The platform owner proposes a price; the admin, now also a finance admin, is the second person.
    price = log.do(
        "proposeContractPrice",
        lambda: owner.post(
            o + "/prices",
            json={
                "model_id": small["id"],
                "basis": "internal_rate",
                "source": "Our rate",
                "lines": [{"unit": "input_token", "usd_per_million": "0.10"}],
            },
        ),
    )
    log.do(
        "createRoleAssignment",
        lambda: owner.post(o + "/role-assignments", json={"user_id": me, "role_code": "finance_admin"}),
    )
    log.do("approveContractPrice", lambda: admin.post(o + f"/prices/{price.json()['id']}/approve"))
    log.do(
        "estimateCost",
        lambda: admin.post(o + "/cost-estimate", json={"model_id": small["id"], "quantities": {"input_token": 100}}),
    )
    public = log.do(
        "proposePublicPrice",
        lambda: owner.post(
            region + "/prices",
            json={
                "model_id": chat["id"],
                "source": "The provider's price page",
                "lines": [{"unit": "input_token", "usd_per_million": "2"}],
            },
        ),
    )
    with services.connect(database[0]) as c:  # a second platform owner, for the second person
        c.execute("insert into identity.platform_owners (user_id) values (%s)", [me])
    log.do("approvePublicPrice", lambda: admin.post(region + f"/prices/{public.json()['id']}/approve"))
    with services.connect(database[0]) as c:
        c.execute("delete from identity.platform_owners where user_id = %s", [me])
    etag = admin.get(d).headers["etag"]
    log.do("changeDeployment", lambda: admin.patch(d, json={"status": "preview"}, headers={"If-Match": etag}))
    log.do(
        "allowProjectModel",
        lambda: admin.post(o + f"/projects/{project.json()['id']}/models", json={"model_id": small["id"]}),
    )
    log.do("removeProjectModel", lambda: admin.delete(o + f"/projects/{project.json()['id']}/models/{small['id']}"))
    # Prices are declined, proposed from a file, and the region's exchange rates added.
    waiting = log.do(
        "proposeContractPrice",
        lambda: owner.post(
            o + "/prices",
            json={
                "model_id": small["id"],
                "source": "Contract 2",
                "lines": [{"unit": "input_token", "usd_per_million": "1"}],
            },
        ),
    )
    log.do(
        "declineContractPrice",
        lambda: admin.post(o + f"/prices/{waiting.json()['id']}/decline", json={"reason": "Not signed yet"}),
    )
    csv_file = (
        "provider,model,unit,usd_per_million,source\n"
        "test-model,test-small,input_token,0.20,Contract 3\ntest-model,test-small,output_token,0.80,Contract 3\n"
    )
    log.do(
        "importPrices",
        lambda: admin.post(o + "/prices/import", content=csv_file, headers={"Content-Type": "text/csv"}),
    )
    other_public = log.do(
        "proposePublicPrice",
        lambda: owner.post(
            region + "/prices",
            json={
                "model_id": chat["id"],
                "source": "Old page",
                "lines": [{"unit": "input_token", "usd_per_million": "3"}],
            },
        ),
    )
    log.do(
        "declinePublicPrice",
        lambda: owner.post(region + f"/prices/{other_public.json()['id']}/decline", json={"reason": "Old page"}),
    )
    log.do(
        "addExchangeRate",
        lambda: owner.post(
            region + "/exchange-rates",
            json={"currency": "AED", "rate_date": "2027-01-01", "units_per_usd": "3.6725", "source": "Central bank"},
        ),
    )
    log.do("removeDeployment", lambda: admin.delete(d))
    # A hosting cost keeps its connected model, so it comes on a model connected again.
    again = log.do(
        "createDeployment",
        lambda: admin.post(
            o + "/deployments",
            json={
                "account_id": made.json()["id"],
                "model_id": small["id"],
                "provider_model_name": "test-small",
                "accepts_formats": ["chat_completions"],
                "processing_location": "this-computer",
            },
        ),
    )
    log.do(
        "addHostingCost",
        lambda: admin.post(
            o + "/hosting-costs",
            json={
                "deployment_id": again.json()["id"],
                "starts_at": "2027-01-01T00:00:00Z",
                "ends_at": "2027-01-02T00:00:00Z",
                "servers": "1",
                "cost_usd": "48",
            },
        ),
    )
    log.do("verifyAudit", lambda: admin.post(o + "/audit-events/verify"))

    # A person's own account ------------------------------------------------------------------------------------------
    log.do("signIn", lambda: person.post("/api/v1/auth/sign-in", json={"email": person_email, "password": GOOD}))
    log.do(
        "changePassword",
        lambda: person.post("/api/v1/me/password", json={"current_password": GOOD, "new_password": NEW}),
    )
    _, _, factor = add_app(person)
    log.do("removeSecondFactor", lambda: person.delete(f"/api/v1/me/second-factors/{factor}"))
    elsewhere = client()
    log.do("signIn", lambda: elsewhere.post("/api/v1/auth/sign-in", json={"email": person_email, "password": NEW}))
    sessions = person.get("/api/v1/me/sessions").json()["items"]
    other = next(x for x in sessions if not x["current"])
    log.do("endMySession", lambda: person.delete(f"/api/v1/me/sessions/{other['id']}"))
    log.do("endAllMySessions", lambda: person.delete("/api/v1/me/sessions"))
    log.do("forgotPassword", lambda: person.post("/api/v1/auth/password/forgot", json={"email": person_email}))
    reset = mail_token(services, person_email, "reset")
    log.do("resetPassword", lambda: person.post("/api/v1/auth/password/reset", json={"token": reset, "password": GOOD}))

    # Microsoft sign-in -----------------------------------------------------------------------------------------------
    log.do("signIn", lambda: person.post("/api/v1/auth/sign-in", json={"email": person_email, "password": GOOD}))
    trip = log.do("linkMicrosoft", lambda: person.post("/api/v1/me/microsoft-link"))
    log.do("finishMicrosoftSignIn", back_from_microsoft(person, microsoft, trip.json()["address"], Person(tenant)))
    newcomer = client()
    trip = log.do("startMicrosoftSignIn", lambda: newcomer.get("/api/v1/auth/microsoft/start", follow_redirects=False))
    log.do("finishMicrosoftSignIn", back_from_microsoft(newcomer, microsoft, trip.headers["location"], Person(tenant)))

    # The end of everything -------------------------------------------------------------------------------------------
    log.do("removeMicrosoftTenant", lambda: admin.delete(o + f"/microsoft-tenants/{tenant}"))
    log.do("removeDomain", lambda: admin.delete(o + f"/domains/{domain}"))
    log.do("removeMember", lambda: admin.delete(o + f"/members/{user}"))
    log.do(
        "suspendOrganization",
        lambda: owner.post(f"/api/v1/region/organizations/{org}/suspend", json={"reason": "Contract ended"}),
    )
    log.do(
        "restoreOrganization",
        lambda: owner.post(f"/api/v1/region/organizations/{org}/restore", json={"reason": "Contract renewed"}),
    )
    log.do("removeLocation", lambda: owner.delete(f"/api/v1/region/locations/{location}"))

    # What was found --------------------------------------------------------------------------------------------------
    changing = {
        r.name
        for r in api_routes(owner.app)
        if r.path.startswith("/api/v1/") and (r.methods - {"GET", "HEAD"} or r.name in CHANGING_READS)
    }
    assert changing - log.seen == set(), "the story must call every operation that changes something"
    assert set(NOT_A_CHANGE) <= changing
