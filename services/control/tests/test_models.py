"""Step 1.15: the model catalog, models found in an account, their abilities, and where they may be used.

Done when: a new model of the test provider is found, tested, priced and allowed for one project.
"""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from conftest import (
    Client,
    Services,
    TestModelServer,
    mails,
    new_org,
    new_project,
    owner_row,
    platform_owner,
    signed_in_member,
    trial_region,
    user_id_of,
)

pytestmark = pytest.mark.services

ORG = "/api/v1/organizations/{}"
REGION = "/api/v1/region"
TRIAL = "this-computer"


class Lab:
    """A customer with an account at the running test model, its admin, a finance admin and the platform owner."""

    def __init__(
        self, control: Client, services: Services, database: tuple[str, Path], test_model: TestModelServer
    ) -> None:
        trial_region(services, database)
        self.services, self.database, self.server = services, database, test_model
        self.owner = platform_owner(control, services, database)
        self.id = new_org(services, database)
        self.admin, email = signed_in_member(control, services, database, self.id, "organization_admin")
        self.admin_email = email
        self.admin_id = user_id_of(services, database, email)
        self.finance, _ = signed_in_member(control, services, database, self.id, "finance_admin")
        self.path = ORG.format(self.id)
        self.allowed: list[str] = []
        self.control = control

    def model(self, name: str) -> dict[str, Any]:
        found: list[dict[str, Any]] = self.admin.get("/api/v1/models", params={"search": name}).json()["items"]
        return next(m for m in found if m["name"] == name)

    def allow(self, *names: str) -> None:
        self.allowed += [self.model(n)["id"] for n in names]
        r = self.owner.put(REGION + f"/organizations/{self.id}/models", json=self.allowed)
        assert r.status_code == 204, r.text

    def provider(self, code: str) -> str:
        found = self.admin.get(self.path + "/providers", params={"limit": 100}).json()["items"]
        return str(next(p["id"] for p in found if p["code"] == code))

    def account(self, **fields: Any) -> dict[str, Any]:
        sub = self.admin.post(
            self.path + "/subscriptions",
            json={"provider_id": self.provider("test-model"), "name": "Test " + uuid.uuid4().hex[:6]},
        ).json()
        r = self.admin.post(
            self.path + "/accounts",
            json={
                "subscription_id": sub["id"],
                "name": "Test model",
                "connection_type": "test_model",
                "sign_in_method": "private_network",
                "is_self_hosted": True,
                "plain_http": True,
                "endpoint_host": self.server.host,
                "base_path": "/v1",
                "owner_id": self.admin_id,
                **fields,
            },
        )
        assert r.status_code == 201, r.text
        return dict(r.json())

    def deploy(self, account: dict[str, Any], name: str = "test-chat", **fields: Any) -> Any:
        model = self.model(fields.pop("model", name))
        body = {
            "account_id": account["id"],
            "model_id": model["id"],
            "provider_model_name": name,
            "accepts_formats": ["embeddings"] if model["kind"] == "embedding" else ["chat_completions"],
            "processing_location": TRIAL,
            **fields,
        }
        return self.admin.post(self.path + "/deployments", json=body)

    def price(self, name: str, *, approve: bool = True, **fields: Any) -> dict[str, Any]:
        body = {
            "model_id": self.model(name)["id"],
            "valid_during": {},
            "basis": "internal_rate",
            "source": "Our rate for the test model",
            "lines": [
                {"unit": "input_token", "usd_per_million": "0.10"},
                {"unit": "cached_input_token", "usd_per_million": "0.01"},
                {"unit": "output_token", "usd_per_million": "0.40"},
            ],
            **fields,
        }
        made = self.finance.post(self.path + "/prices", json=body)
        assert made.status_code == 201, made.text
        if not approve:
            return dict(made.json())
        done = self.owner.post(self.path + f"/prices/{made.json()['id']}/approve")
        assert done.status_code == 200, done.text
        return dict(done.json())

    def add_to_catalog(self, name: str, kind: str = "chat") -> dict[str, Any]:
        """A model the platform owner adds to the catalog and allows for this customer."""
        made = self.owner.post(
            REGION + "/models",
            json={"provider_id": self.provider("test-model"), "name": name, "made_by": "Test model", "kind": kind},
        )
        assert made.status_code == 201, made.text
        self.allow(name)
        return dict(made.json())

    def change(self, deployment: dict[str, Any] | Any, **changes: Any) -> Any:
        record = deployment if isinstance(deployment, dict) else deployment.json()
        path = self.path + f"/deployments/{record['id']}"
        etag = self.admin.get(path).headers["etag"]
        return self.admin.patch(path, json=changes, headers={"If-Match": etag})


@pytest.fixture
def lab(control: Client, services: Services, database: tuple[str, Path], test_model: TestModelServer) -> Lab:
    return Lab(control, services, database, test_model)


# The catalog ------------------------------------------------------------------------------------------------------


def test_the_catalog_of_this_release_is_there_with_dated_abilities(lab: Lab) -> None:
    names = {m["name"] for m in lab.admin.get("/api/v1/models", params={"limit": 100}).json()["items"]}
    assert {"test-chat", "test-embed"} <= names
    assert "test-small" not in names  # left out of the file: it is how a new model looks
    chat = lab.admin.get(f"/api/v1/models/{lab.model('test-chat')['id']}").json()
    assert chat["kind"] == "chat"
    assert chat["capabilities"]["context_tokens"] == 32000
    assert chat["capabilities"]["supports_streaming"] is True
    assert chat["capabilities"]["valid_during"]["until"] is None


def test_loading_the_catalog_again_adds_only_what_is_missing(
    lab: Lab, services: Services, database: tuple[str, Path]
) -> None:
    from llm_control.catalog_file import load_catalog, read_catalog

    model = lab.model("test-embed")
    r = lab.owner.patch(
        REGION + f"/models/{model['id']}", json={"lifecycle": "deprecated"}, headers={"If-Match": model["etag"]}
    )
    assert r.status_code == 200, r.text
    app = lab.admin.app
    assert isinstance(app, FastAPI)
    assert load_catalog(app.state.platform_database, read_catalog()) == 0
    assert lab.model("test-embed")["lifecycle"] == "deprecated"  # the platform owner's change stays
    (count,) = owner_row(services, database, "select count(*) from catalog.models where name = 'test-chat'", [])
    assert count == 1


def test_the_platform_owner_adds_a_found_model_and_records_its_abilities_from_a_date(lab: Lab) -> None:
    provider = lab.provider("test-model")
    made = lab.owner.post(
        REGION + "/models",
        json={
            "provider_id": provider,
            "name": "made-up-" + uuid.uuid4().hex[:8],
            "made_by": "Test model",
            "kind": "chat",
        },
    )
    assert made.status_code == 201, made.text
    assert made.json()["lifecycle"] == "preview"
    m = REGION + f"/models/{made.json()['id']}/capabilities"
    first = lab.owner.post(m, json={"valid_during": {}, "context_tokens": 16000, "supports_streaming": True})
    assert first.status_code == 201, first.text
    soon = (datetime.now(UTC) + timedelta(days=30)).replace(microsecond=0)
    later = lab.owner.post(m, json={"valid_during": {"from": soon.isoformat()}, "context_tokens": 32000})
    assert later.status_code == 201, later.text
    # The first period now ends where the new one starts, so old requests keep what the model could do then.
    periods = owner_row(
        lab.services,
        lab.database,
        "select count(*) filter (where upper(valid_during) = %s) from catalog.model_capabilities where model_id = %s",
        [soon, made.json()["id"]],
    )
    assert periods == (1,)
    between = soon - timedelta(days=1)
    earlier = lab.owner.post(m, json={"valid_during": {"from": between.isoformat()}, "context_tokens": 1})
    assert (earlier.status_code, earlier.json()["error"]["code"]) == (409, "abilities_overlap")
    # Never from a moment that has passed: requests already made keep what the model could do then.
    past = lab.owner.post(m, json={"valid_during": {"from": "2026-12-31T00:00:00Z"}, "context_tokens": 1})
    assert (past.status_code, past.json()["error"]["param"]) == (422, "valid_during")
    # A period of abilities has no end of its own: the next one ends it.
    ends = lab.owner.post(m, json={"valid_during": {"until": "2030-01-01T00:00:00Z"}, "context_tokens": 1})
    assert ends.status_code == 422
    # Nobody but the platform owner changes the catalog.
    r = lab.admin.post(REGION + "/models", json={"provider_id": provider, "name": "x", "made_by": "x", "kind": "chat"})
    assert r.status_code == 404  # the region's pages do not exist for anyone else


def test_an_embedding_model_needs_its_vector_space(lab: Lab) -> None:
    r = lab.owner.post(
        REGION + "/models",
        json={"provider_id": lab.provider("test-model"), "name": "e-1", "made_by": "x", "kind": "embedding"},
    )
    assert (r.status_code, r.json()["error"]["param"]) == (422, "vector_space")


def test_a_customer_may_use_only_the_models_the_platform_owner_chose(lab: Lab) -> None:
    assert lab.admin.get(lab.path + "/allowed-models").json()["items"] == []
    lab.allow("test-chat")
    (only,) = lab.admin.get(lab.path + "/allowed-models").json()["items"]
    assert only["model_id"] == lab.model("test-chat")["id"]
    listed = lab.owner.get(REGION + f"/organizations/{lab.id}/models").json()["items"]
    assert [x["model_id"] for x in listed] == [only["model_id"]]
    r = lab.admin.put(REGION + f"/organizations/{lab.id}/models", json=[])
    assert r.status_code == 404


# Models found in an account ----------------------------------------------------------------------------------------


def test_looking_in_an_account_shows_new_ready_and_not_allowed_models(lab: Lab) -> None:
    lab.allow("test-chat")
    account = lab.account()
    r = lab.admin.post(lab.path + f"/accounts/{account['id']}/discover")
    assert r.status_code == 200, r.text
    found = {x["name"]: x for x in r.json()["items"]}
    assert found["test-chat"]["state"] == "ready"
    assert found["test-chat"]["model_id"] == lab.model("test-chat")["id"]
    assert found["test-embed"]["state"] == "not_allowed"  # in the catalog, but not chosen for this customer
    assert found["test-small"] == {
        "name": "test-small",
        "state": "new",
        "model_id": None,
        "kind": None,
        "deployment_id": None,
    }


def test_a_connected_model_is_in_use_and_one_the_account_no_longer_offers_is_missing(lab: Lab) -> None:
    lab.allow("test-chat")
    account = lab.account()
    used = lab.deploy(account)
    assert used.status_code == 201, used.text
    gone_name = "gone-" + uuid.uuid4().hex[:8]  # in the catalog, but the test model does not offer it
    lab.add_to_catalog(gone_name)
    gone = lab.deploy(account, gone_name)
    assert gone.status_code == 201, gone.text
    found = {x["name"]: x for x in lab.admin.post(lab.path + f"/accounts/{account['id']}/discover").json()["items"]}
    assert (found["test-chat"]["state"], found["test-chat"]["deployment_id"]) == ("in_use", used.json()["id"])
    assert found[gone_name]["state"] == "missing"


def test_looking_in_an_account_that_is_switched_off_says_why(lab: Lab) -> None:
    account = lab.account()
    etag = lab.admin.get(lab.path + f"/accounts/{account['id']}").headers["etag"]
    lab.admin.patch(lab.path + f"/accounts/{account['id']}", json={"status": "disabled"}, headers={"If-Match": etag})
    r = lab.admin.post(lab.path + f"/accounts/{account['id']}/discover")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "account_off")


# Connecting a model: only inside the region, and only with a price -------------------------------------------------


def test_a_model_the_customer_may_not_use_cannot_be_connected(lab: Lab) -> None:
    r = lab.deploy(lab.account())
    assert (r.status_code, r.json()["error"]["param"]) == (422, "model_id")


def test_a_model_outside_the_region_cannot_be_added(lab: Lab) -> None:
    lab.allow("test-chat")
    account = lab.account()
    # A place the region file lists, but the platform owner has not approved.
    r = lab.deploy(account, processing_location="openai-uae")
    assert (r.status_code, r.json()["error"]["param"]) == (422, "processing_location")
    r = lab.deploy(account, processing_location="us-east-1")
    assert (r.status_code, r.json()["error"]["param"]) == (422, "processing_location")


def test_a_model_on_an_account_whose_address_the_region_does_not_list_cannot_be_added_or_used(
    lab: Lab, services: Services, database: tuple[str, Path]
) -> None:
    lab.allow("test-chat")
    account = lab.account()
    made = lab.deploy(account)
    lab.price("test-chat")
    # The region file no longer names the server: the account is now outside the region.
    with services.connect(database[0]) as c:
        c.execute(
            "update gateway.provider_accounts set endpoint_host = 'test-model-elsewhere:8010' where id = %s",
            [account["id"]],
        )
    r = lab.change(made, status="preview")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "not_allowed_here")
    r = lab.deploy(account)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "not_allowed_here")
    tested = lab.admin.post(lab.path + f"/deployments/{made.json()['id']}/ability-tests")
    assert (tested.status_code, tested.json()["error"]["code"]) == (409, "not_allowed_here")


def test_a_model_without_an_approved_price_cannot_be_used(lab: Lab) -> None:
    lab.allow("test-chat")
    account = lab.account()
    early = lab.deploy(account, status="preview")
    assert (early.status_code, early.json()["error"]["code"]) == (409, "needs_price")
    made = lab.deploy(account)
    assert made.status_code == 201, made.text
    assert (made.json()["status"], made.json()["has_price"]) == ("waiting", False)
    lab.price("test-chat", approve=False)  # only proposed
    r = lab.change(made, status="preview")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "needs_price")
    lab.price("test-chat")
    r = lab.change(made, status="preview")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["has_price"]) == ("preview", True)
    r = lab.change(made, status="enabled")
    assert (r.json()["status"], r.json()["approved_by"]) == ("enabled", lab.admin_id)
    r = lab.change(made, status="disabled")
    assert r.json()["status"] == "disabled"


def test_a_model_of_another_provider_cannot_come_through_this_account(lab: Lab) -> None:
    provider = lab.owner.get(REGION + "/providers", params={"limit": 100}).json()["items"]
    openai = next(p["id"] for p in provider if p["code"] == "openai")
    made = lab.owner.post(
        REGION + "/models", json={"provider_id": openai, "name": "made-up-gpt", "made_by": "OpenAI", "kind": "chat"}
    )
    lab.allow("test-chat")
    lab.allowed.append(made.json()["id"])
    lab.owner.put(REGION + f"/organizations/{lab.id}/models", json=lab.allowed)
    r = lab.deploy(lab.account(), "made-up-gpt", model="made-up-gpt")
    assert (r.status_code, r.json()["error"]["param"]) == (422, "model_id")


def test_a_retired_catalog_model_cannot_be_put_into_use(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.deploy(lab.account())
    lab.price("test-chat")
    model = lab.model("test-chat")
    lab.owner.patch(
        REGION + f"/models/{model['id']}", json={"lifecycle": "retired"}, headers={"If-Match": model["etag"]}
    )
    try:
        r = lab.change(made, status="preview")
        assert (r.status_code, r.json()["error"]["code"]) == (409, "model_retired")
    finally:
        model = lab.model("test-chat")
        lab.owner.patch(
            REGION + f"/models/{model['id']}", json={"lifecycle": "available"}, headers={"If-Match": model["etag"]}
        )


def test_a_model_in_use_stays_in_the_customers_list(lab: Lab) -> None:
    lab.allow("test-chat")
    lab.deploy(lab.account())
    r = lab.owner.put(REGION + f"/organizations/{lab.id}/models", json=[])
    assert (r.status_code, r.json()["error"]["code"]) == (409, "in_use")


# What a model can do --------------------------------------------------------------------------------------------------


def test_every_ability_is_tested_with_small_real_calls(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.deploy(lab.account()).json()
    r = lab.admin.post(lab.path + f"/deployments/{made['id']}/ability-tests")
    assert r.status_code == 200, r.text
    results = {x["ability"]: x for x in r.json()["items"]}
    assert results["chat"]["result"] == "works"
    assert results["streaming"]["result"] == "works"
    assert results["streaming"]["details"]["first_words_ms"] >= 0
    # The test model answers, but does not use tools, see pictures, read documents, follow a format or think.
    for ability in ("tools", "images", "documents", "structured_output", "reasoning_levels"):
        assert results[ability]["result"] == "not_possible", ability
    assert results["audio"] == {**results["audio"], "result": "not_possible", "details": {"planned": "release 2"}}
    listed = lab.admin.get(lab.path + f"/deployments/{made['id']}/ability-tests").json()["items"]
    assert {x["ability"] for x in listed} == set(results)
    assert all(x["started_by"] == lab.admin_id for x in listed)


def test_an_embedding_model_is_tested_as_one(lab: Lab) -> None:
    lab.allow("test-embed")
    made = lab.deploy(lab.account(), "test-embed").json()
    (only,) = lab.admin.post(lab.path + f"/deployments/{made['id']}/ability-tests").json()["items"]
    assert (only["ability"], only["result"]) == ("embeddings", "works")
    assert only["details"]["dimensions"] > 0


def test_a_withdrawn_model_is_retired_at_its_first_such_answer_and_its_owner_is_told(lab: Lab) -> None:
    lab.allow("test-chat")
    account = lab.account()
    gone_name = "gone-" + uuid.uuid4().hex[:8]
    lab.add_to_catalog(gone_name)
    made = lab.deploy(account, gone_name).json()
    r = lab.admin.post(lab.path + f"/deployments/{made['id']}/ability-tests")
    assert r.status_code == 200, r.text
    results = {x["ability"]: x["result"] for x in r.json()["items"]}
    assert results["chat"] == "failed"
    shown = lab.admin.get(lab.path + f"/deployments/{made['id']}").json()
    assert shown["status"] == "retired"
    told = [m for m in mails(lab.services, lab.admin_email) if gone_name in m]
    assert len(told) == 1, "the account's owner hears once that the model was withdrawn"
    again = lab.change(shown, status="preview")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "retired")


# Findings of the review of step 1.15 --------------------------------------------------------------------------------


def test_a_model_is_connected_only_under_its_own_name_at_the_provider(lab: Lab) -> None:
    lab.allow("test-chat")
    lab.price("test-chat")
    account = lab.account()
    # test-small is not in the catalog: it cannot come in under test-chat's name, or test-chat's price.
    other = lab.deploy(account, "test-small", model="test-chat")
    assert (other.status_code, other.json()["error"]["param"]) == (422, "provider_model_name")
    made = lab.deploy(account)
    assert made.status_code == 201, made.text
    renamed = lab.change(made, provider_model_name="test-embed")
    assert (renamed.status_code, renamed.json()["error"]["param"]) == (422, "provider_model_name")


def test_a_name_at_the_provider_has_no_line_breaks(lab: Lab) -> None:
    lab.allow("test-chat")
    r = lab.deploy(lab.account(), "test-chat\nBcc: someone@example.com", model="test-chat")
    assert r.status_code == 422


def test_a_price_step_too_large_for_the_database_is_refused_plainly(lab: Lab) -> None:
    lab.allow("test-chat")
    r = lab.finance.post(
        lab.path + "/prices",
        json={
            "model_id": lab.model("test-chat")["id"],
            "source": "Our rate",
            "lines": [{"unit": "input_token", "from_input_tokens": 10**12, "usd_per_million": "1"}],
        },
    )
    assert (r.status_code, r.json()["error"]["code"]) == (422, "invalid_request")  # the common shape, not a 500


def test_a_connected_catalog_model_keeps_its_provider_kind_and_name(lab: Lab) -> None:
    name = "kept-" + uuid.uuid4().hex[:8]
    model = lab.add_to_catalog(name)
    made = lab.deploy(lab.account(), name)
    assert made.status_code == 201, made.text
    path = REGION + f"/models/{model['id']}"
    for change in ({"provider_id": lab.provider("openai")}, {"kind": "rerank"}, {"name": name + "-x"}):
        etag = lab.owner.get(f"/api/v1/models/{model['id']}").json()["etag"]
        r = lab.owner.patch(path, json=change, headers={"If-Match": etag})
        assert (r.status_code, r.json()["error"]["code"]) == (409, "in_use"), change
    etag = lab.owner.get(f"/api/v1/models/{model['id']}").json()["etag"]
    fine = lab.owner.patch(path, json={"made_by": "Test model, again"}, headers={"If-Match": etag})
    assert fine.status_code == 200, fine.text


# Which projects may use it ------------------------------------------------------------------------------------------


def test_a_model_is_allowed_for_chosen_projects_with_an_optional_end(lab: Lab) -> None:
    lab.allow("test-chat")
    project = new_project(lab.admin, lab.id, lab.admin_id)
    p = lab.path + f"/projects/{project['id']}/models"
    until = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    r = lab.admin.post(p, json={"model_id": lab.model("test-chat")["id"], "expires_at": until})
    assert r.status_code == 201, r.text
    (listed,) = lab.admin.get(p).json()["items"]
    assert listed["model_id"] == lab.model("test-chat")["id"]
    assert listed["expires_at"] is not None
    again = lab.admin.post(p, json={"model_id": lab.model("test-chat")["id"]})
    assert again.status_code == 409
    not_allowed = lab.admin.post(p, json={"model_id": lab.model("test-embed")["id"]})
    assert (not_allowed.status_code, not_allowed.json()["error"]["param"]) == (422, "model_id")
    assert lab.admin.delete(p + f"/{lab.model('test-chat')['id']}").status_code == 204
    assert lab.admin.get(p).json()["items"] == []


# Prices -----------------------------------------------------------------------------------------------------------


def test_a_price_needs_a_second_person(lab: Lab, control: Client) -> None:
    lab.allow("test-chat")
    proposed = lab.price("test-chat", approve=False)
    assert proposed["status"] == "proposed"
    assert [line["usd_per_million"] for line in proposed["lines"]] == ["0.10000000", "0.01000000", "0.40000000"]
    own = lab.finance.post(lab.path + f"/prices/{proposed['id']}/approve")
    assert (own.status_code, own.json()["error"]["code"]) == (403, "second_person_needed")
    other, _ = signed_in_member(control, lab.services, lab.database, lab.id, "finance_admin")
    done = other.post(lab.path + f"/prices/{proposed['id']}/approve")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "approved"
    prices = lab.admin.get(lab.path + "/prices", params={"model_id": lab.model("test-chat")["id"]}).json()["items"]
    assert [p["id"] for p in prices] == [proposed["id"]]


def test_a_new_price_ends_the_old_one_and_never_changes_it(lab: Lab) -> None:
    lab.allow("test-chat")
    first = lab.price("test-chat")
    later = (datetime.now(UTC) + timedelta(days=10)).replace(microsecond=0)
    second = lab.price("test-chat", valid_during={"from": later.isoformat()})
    assert second["status"] == "approved"
    old = next(p for p in lab.admin.get(lab.path + "/prices").json()["items"] if p["id"] == first["id"])
    assert datetime.fromisoformat(old["valid_during"]["until"]) == later
    assert old["lines"] == first["lines"]


def test_a_price_whose_start_has_passed_is_not_approved(lab: Lab) -> None:
    lab.allow("test-chat")
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    made = lab.finance.post(
        lab.path + "/prices",
        json={
            "model_id": lab.model("test-chat")["id"],
            "valid_during": {"from": past},
            "source": "x",
            "lines": [{"unit": "input_token", "usd_per_million": "1"}],
        },
    )
    assert (made.status_code, made.json()["error"]["param"]) == (422, "valid_during")


def test_only_finance_admins_and_the_platform_owner_propose_prices(lab: Lab) -> None:
    lab.allow("test-chat")
    r = lab.admin.post(
        lab.path + "/prices",
        json={
            "model_id": lab.model("test-chat")["id"],
            "valid_during": {},
            "source": "x",
            "lines": [{"unit": "input_token", "usd_per_million": "1"}],
        },
    )
    assert r.status_code == 403


def test_a_price_for_a_model_the_customer_may_not_use_is_refused(lab: Lab) -> None:
    r = lab.finance.post(
        lab.path + "/prices",
        json={
            "model_id": lab.model("test-embed")["id"],
            "valid_during": {},
            "source": "x",
            "lines": [{"unit": "input_token", "usd_per_million": "1"}],
        },
    )
    assert (r.status_code, r.json()["error"]["param"]) == (422, "model_id")


def test_a_public_price_for_the_region_needs_a_second_platform_owner(
    lab: Lab, control: Client, services: Services, database: tuple[str, Path]
) -> None:
    body = {
        "model_id": lab.model("test-embed")["id"],
        "valid_during": {},
        "source": "The provider's price page",
        "lines": [{"unit": "input_token", "usd_per_million": "0.02"}],
    }
    made = lab.owner.post(REGION + "/prices", json=body)
    assert made.status_code == 201, made.text
    assert made.json()["organization_id"] is None
    own = lab.owner.post(REGION + f"/prices/{made.json()['id']}/approve")
    assert (own.status_code, own.json()["error"]["code"]) == (403, "second_person_needed")
    other = platform_owner(control, services, database)
    done = other.post(REGION + f"/prices/{made.json()['id']}/approve")
    assert done.status_code == 200, done.text
    # Every customer sees it.
    listed = lab.admin.get(lab.path + "/prices", params={"model_id": body["model_id"]}).json()["items"]
    assert made.json()["id"] in {p["id"] for p in listed}


# Done when -----------------------------------------------------------------------------------------------------------


def test_done_when_a_new_model_is_found_tested_priced_and_allowed_for_one_project(lab: Lab) -> None:
    account = lab.account()
    found = {x["name"]: x for x in lab.admin.post(lab.path + f"/accounts/{account['id']}/discover").json()["items"]}
    assert found["test-small"]["state"] == "new"
    made = lab.owner.post(
        REGION + "/models",
        json={"provider_id": lab.provider("test-model"), "name": "test-small", "made_by": "Test model", "kind": "chat"},
    ).json()
    lab.owner.post(REGION + f"/models/{made['id']}/capabilities", json={"valid_during": {}, "context_tokens": 32000})
    lab.allow("test-small")
    found = {x["name"]: x for x in lab.admin.post(lab.path + f"/accounts/{account['id']}/discover").json()["items"]}
    assert found["test-small"]["state"] == "ready"
    deployment = lab.deploy(account, "test-small")
    assert deployment.status_code == 201, deployment.text
    tested = {
        x["ability"]: x["result"]
        for x in lab.admin.post(lab.path + f"/deployments/{deployment.json()['id']}/ability-tests").json()["items"]
    }
    assert tested["chat"] == "works"
    lab.price("test-small")
    project = new_project(lab.admin, lab.id, lab.admin_id)
    r = lab.admin.post(lab.path + f"/projects/{project['id']}/models", json={"model_id": made["id"]})
    assert r.status_code == 201, r.text
    preview = lab.change(deployment, status="preview")
    assert preview.json()["status"] == "preview", preview.text


# Who may do what -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("role", "reads"), [("security_admin", True), ("analyst", True), ("auditor", True)])
def test_other_roles_see_models_but_change_nothing(
    lab: Lab, control: Client, services: Services, database: tuple[str, Path], role: str, reads: bool
) -> None:
    lab.allow("test-chat")
    made = lab.deploy(lab.account()).json()
    person, _ = signed_in_member(control, services, database, lab.id, role)
    assert (person.get(lab.path + "/deployments").status_code == 200) == reads
    assert person.post(lab.path + f"/deployments/{made['id']}/ability-tests").status_code == 403
    etag = lab.admin.get(lab.path + f"/deployments/{made['id']}").headers["etag"]
    r = person.patch(lab.path + f"/deployments/{made['id']}", json={"status": "disabled"}, headers={"If-Match": etag})
    assert r.status_code == 403


def test_removing_a_connected_model(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.deploy(lab.account()).json()
    lab.admin.post(lab.path + f"/deployments/{made['id']}/ability-tests")
    assert lab.admin.delete(lab.path + f"/deployments/{made['id']}").status_code == 204
    assert lab.admin.get(lab.path + f"/deployments/{made['id']}").status_code == 404


def test_the_approved_places_are_listed_for_the_customer(lab: Lab) -> None:
    codes = {x["code"]: x for x in lab.admin.get(lab.path + "/locations").json()["items"]}
    assert codes[TRIAL]["trial_only"] is True
