"""Step 1.16: prices with dates, the calculator, declining, files, exchange rates and hosting costs.

Done when: a price change starts on its date without altering the cost of any earlier request.
"""

import base64
import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import REGION, Client, Lab, Services, new_org, owner_row, signed_in_member

pytestmark = pytest.mark.services

ONE_CALL = {"input_token": 1200, "output_token": 300}


def estimate(lab: Lab, **body: Any) -> Any:
    return lab.admin.post(lab.path + "/cost-estimate", json={"model_id": lab.model("test-chat")["id"], **body})


def priced(lab: Lab) -> dict[str, Any]:
    lab.allow("test-chat")
    return lab.price("test-chat")  # $0.10 in, $0.01 from cache, $0.40 out, per million


def own(lab: Lab, **params: Any) -> list[dict[str, Any]]:
    """This company's contract prices. Public prices other tests added are seen by every company."""
    found: list[dict[str, Any]] = lab.admin.get(lab.path + "/prices", params=params).json()["items"]
    return [p for p in found if p["organization_id"] == str(lab.id)]


def later(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat()


# The calculator -----------------------------------------------------------------------------------------------------


def test_the_calculator_gives_one_call_and_a_day_to_the_last_decimal(lab: Lab) -> None:
    price = priced(lab)
    r = estimate(lab, quantities=ONE_CALL, requests=5000)
    assert r.status_code == 200, r.text
    found = r.json()
    # 6,000,000 x $0.10 + 1,500,000 x $0.40, per million: $0.60 + $0.60.
    assert found["total_usd"] == "1.2000000000"
    assert found["per_request_usd"] == "0.0002400000"
    assert [(x["unit"], x["quantity"], x["usd_per_million"], x["cost_usd"]) for x in found["lines"]] == [
        ("input_token", "6000000", "0.10000000", "0.6000000000"),
        ("output_token", "1500000", "0.40000000", "0.6000000000"),
    ]
    assert (found["price_id"], found["basis"], found["unpriced_units"]) == (price["id"], "internal_rate", [])
    assert (found["currency"], found["display_total"]) == ("USD", None)


def test_a_model_without_a_price_has_no_cost_never_zero(lab: Lab) -> None:
    lab.allow("test-chat")
    r = estimate(lab, quantities=ONE_CALL)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "no_price")


def test_a_unit_the_price_does_not_cover_is_named(lab: Lab) -> None:
    priced(lab)
    found = estimate(lab, quantities={"input_token": 10, "reasoning_token": 5}).json()
    assert (found["total_usd"], found["unpriced_units"]) == (None, ["reasoning_token"])


def test_quantities_are_exact_numbers(lab: Lab) -> None:
    priced(lab)
    assert estimate(lab, quantities={"input_token": 1.5}).status_code == 422  # never floating point
    assert estimate(lab, quantities={"input_token": -1}).status_code == 422
    assert estimate(lab, quantities={"made_up_unit": 1}).status_code == 422
    assert estimate(lab, quantities=ONE_CALL, requests=0).status_code == 422


def test_a_long_request_costs_the_long_price_on_every_token(lab: Lab) -> None:
    lab.allow("test-chat")
    lab.price(
        "test-chat",
        lines=[
            {"unit": "input_token", "usd_per_million": "3"},
            {"unit": "output_token", "usd_per_million": "15"},
            {"unit": "input_token", "from_input_tokens": 200_001, "usd_per_million": "6"},
            {"unit": "output_token", "from_input_tokens": 200_001, "usd_per_million": "22.50"},
        ],
    )
    found = estimate(lab, quantities={"input_token": 200_001, "output_token": 1000}).json()
    assert found["total_usd"] == "1.2225060000"
    assert {x["from_input_tokens"] for x in found["lines"]} == {200_001}


def test_the_contract_price_of_a_company_comes_before_the_public_price(
    lab: Lab, services: Services, database: tuple[str, Path]
) -> None:
    name = "public-" + uuid.uuid4().hex[:8]  # its own model: a public price is seen by every company
    model = lab.add_to_catalog(name)["id"]
    with services.connect(database[0]) as c:  # a public price, as if a second platform owner approved it
        found = c.execute(
            "insert into catalog.price_versions (model_id, valid_during, source)"
            " values (%s, tstzrange(now() - interval '1 day', null), 'Provider page') returning id",
            [model],
        ).fetchone()
        assert found is not None
        (public,) = found
        c.execute(
            "insert into catalog.price_lines (price_version_id, unit, usd_per_million) values (%s, 'input_token', 9)",
            [public],
        )
        c.execute(
            "update catalog.price_versions set status = 'approved', approved_at = now(),"
            " approved_by = (select user_id from identity.platform_owners limit 1) where id = %s",
            [public],
        )
    asked = {"model_id": model, "quantities": {"input_token": 1_000_000}}
    assert lab.admin.post(lab.path + "/cost-estimate", json=asked).json()["total_usd"] == "9.0000000000"
    contract = lab.price(name)
    found = lab.admin.post(lab.path + "/cost-estimate", json=asked).json()
    assert (found["price_id"], found["total_usd"]) == (contract["id"], "0.1000000000")


def test_a_price_change_starts_on_its_date_without_altering_earlier_requests(lab: Lab) -> None:
    first = priced(lab)
    tomorrow, in_ten_days = later(1), later(10)
    second = lab.price(
        "test-chat",
        valid_during={"from": in_ten_days},
        lines=[{"unit": "input_token", "usd_per_million": "0.20"}, {"unit": "output_token", "usd_per_million": "1"}],
    )
    # The first price now ends where the second starts.
    before = estimate(lab, quantities=ONE_CALL, at=tomorrow).json()
    after = estimate(lab, quantities=ONE_CALL, at=later(11)).json()
    assert (before["price_id"], before["total_usd"]) == (first["id"], "0.0002400000")
    assert (after["price_id"], after["total_usd"]) == (second["id"], "0.0005400000")
    # A moment before any price had none, and stays so.
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    r = estimate(lab, quantities=ONE_CALL, at=yesterday)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "no_price")
    # The approved first price kept its lines: only its end was set.
    shown = {p["id"]: p for p in lab.admin.get(lab.path + "/prices", params={"status": "approved"}).json()["items"]}
    assert shown[first["id"]]["lines"] == first["lines"]
    assert shown[first["id"]]["valid_during"]["until"] is not None


# Declining a proposal -----------------------------------------------------------------------------------------------


def test_a_proposal_can_be_declined_and_then_never_approved(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.price("test-chat", approve=False)
    r = lab.owner.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "The contract is not signed"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    again = lab.owner.post(lab.path + f"/prices/{made['id']}/approve")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "not_proposed")
    twice = lab.owner.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "Again"})
    assert (twice.status_code, twice.json()["error"]["code"]) == (409, "not_proposed")


def test_the_person_who_proposed_a_price_may_take_it_back(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.price("test-chat", approve=False)
    r = lab.finance.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "A typing mistake"})
    assert r.status_code == 200, r.text


def test_an_approved_price_cannot_be_declined(lab: Lab) -> None:
    made = priced(lab)
    r = lab.owner.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "Too late"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "not_proposed")


# Files --------------------------------------------------------------------------------------------------------------


def test_prices_are_exported_as_a_file_a_spreadsheet_shows_as_text(lab: Lab) -> None:
    priced(lab)
    lab.price("test-chat", approve=False, source="=HYPERLINK(1)")
    r = lab.admin.get(lab.path + "/prices", headers={"Accept": "text/csv"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    rows = [row for row in csv.DictReader(io.StringIO(r.text)) if row["model"] == "test-chat"]
    assert rows
    assert {row["provider"] for row in rows} == {"test-model"}
    assert ("approved", "input_token", "0.10000000") in {(x["status"], x["unit"], x["usd_per_million"]) for x in rows}
    assert "'=HYPERLINK(1)" in {row["source"] for row in rows}  # never run as a formula


def test_an_imported_file_only_proposes_prices(lab: Lab) -> None:
    lab.allow("test-chat", "test-embed")
    text = (
        "provider,model,service_tier,basis,from,unit,from_input_tokens,usd_per_million,source\n"
        f"test-model,test-chat,standard,contract_price,{later(5)},input_token,0,0.12,Contract 7\n"
        f"test-model,test-chat,standard,contract_price,{later(5)},output_token,0,0.48,Contract 7\n"
        "test-model,test-embed,standard,contract_price,,input_token,0,0.02,Contract 7\n"
    )
    r = lab.finance.post(lab.path + "/prices/import", content=text, headers={"Content-Type": "text/csv"})
    assert r.status_code == 201, r.text
    made = r.json()["items"]
    assert sorted(len(p["lines"]) for p in made) == [1, 2]  # one proposal for each model and start
    assert {p["status"] for p in made} == {"proposed"}
    assert own(lab, status="approved") == []


def test_a_wrong_row_in_a_file_names_its_line_and_proposes_nothing(lab: Lab) -> None:
    lab.allow("test-chat")
    text = (
        "provider,model,service_tier,basis,from,unit,from_input_tokens,usd_per_million,source\n"
        "test-model,test-chat,standard,contract_price,,input_token,0,0.12,Contract 7\n"
        "test-model,test-chat,standard,contract_price,,output_token,0,lots,Contract 7\n"
    )
    r = lab.finance.post(lab.path + "/prices/import", content=text, headers={"Content-Type": "text/csv"})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "line 3")
    assert own(lab) == []
    unknown = text.replace("test-chat", "not-in-the-catalog")
    r = lab.finance.post(lab.path + "/prices/import", content=unknown, headers={"Content-Type": "text/csv"})
    assert (r.status_code, r.json()["error"]["param"]) == (422, "line 2")


# Exchange rates, for showing amounts ---------------------------------------------------------------------------------


def test_the_platform_owner_adds_exchange_rates_and_amounts_are_shown_in_the_company_currency(
    lab: Lab, services: Services, database: tuple[str, Path]
) -> None:
    priced(lab)
    today = datetime.now(UTC).date()
    for day, rate in ((today - timedelta(days=3), "3.60000000"), (today, "3.67250000")):
        r = lab.owner.post(
            REGION + "/exchange-rates",
            json={"currency": "AED", "rate_date": day.isoformat(), "units_per_usd": rate, "source": "Central bank"},
        )
        assert r.status_code == 201, r.text
    twice = lab.owner.post(
        REGION + "/exchange-rates",
        json={"currency": "AED", "rate_date": today.isoformat(), "units_per_usd": "4", "source": "Central bank"},
    )
    assert (twice.status_code, twice.json()["error"]["code"]) == (409, "rate_added")
    listed = lab.owner.get(REGION + "/exchange-rates", params={"currency": "AED"}).json()["items"]
    assert [x["units_per_usd"] for x in listed][:2] == ["3.67250000", "3.60000000"]  # newest first
    with services.connect(database[0]) as c:
        c.execute("update tenancy.organizations set display_currency = 'AED' where id = %s", [lab.id])
    found = estimate(lab, quantities=ONE_CALL, requests=5000).json()
    assert found["total_usd"] == "1.2000000000"  # the cost stays in US dollars
    # $1.20 x 3.6725 = 4.407, shown with two decimals.
    assert (found["currency"], found["display_total"], found["rate_date"]) == ("AED", "4.41", today.isoformat())
    # Nobody but the platform owner sees the region's pages.
    assert lab.admin.get(REGION + "/exchange-rates").status_code == 404


def test_an_exchange_rate_is_for_another_currency_and_positive(lab: Lab) -> None:
    for body in (
        {"currency": "USD", "rate_date": "2027-01-01", "units_per_usd": "1", "source": "x"},
        {"currency": "aed", "rate_date": "2027-01-01", "units_per_usd": "1", "source": "x"},
        {"currency": "EUR", "rate_date": "2027-01-01", "units_per_usd": "0", "source": "x"},
        {"currency": "EUR", "rate_date": "2027-01-01", "units_per_usd": 0.9, "source": "x"},
    ):
        assert lab.owner.post(REGION + "/exchange-rates", json=body).status_code == 422, body


# What our own servers cost --------------------------------------------------------------------------------------------


def test_the_hosting_cost_of_a_model_we_host_is_kept_apart_from_its_internal_rate(lab: Lab) -> None:
    priced(lab)
    deployment = lab.deploy(lab.account()).json()
    body = {
        "deployment_id": deployment["id"],
        "starts_at": "2027-01-01T00:00:00Z",
        "ends_at": "2027-01-02T00:00:00Z",
        "servers": "2",
        "cost_usd": "96.5000000000",
        "source": "manual",
    }
    r = lab.finance.post(lab.path + "/hosting-costs", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["cost_usd"] == "96.5000000000"
    twice = lab.finance.post(lab.path + "/hosting-costs", json=body)
    assert (twice.status_code, twice.json()["error"]["code"]) == (409, "cost_added")
    wrong = lab.finance.post(lab.path + "/hosting-costs", json={**body, "ends_at": body["starts_at"]})
    assert wrong.status_code == 422
    listed = lab.admin.get(lab.path + "/hosting-costs", params={"deployment_id": deployment["id"]}).json()["items"]
    assert [x["cost_usd"] for x in listed] == ["96.5000000000"]
    # The internal rate of requests is never added to it: the estimate shows only the rate.
    assert estimate(lab, quantities=ONE_CALL).json()["total_usd"] == "0.0002400000"


def test_only_a_model_we_host_has_a_hosting_cost(lab: Lab, services: Services, database: tuple[str, Path]) -> None:
    lab.allow("test-chat")
    account = lab.account()
    deployment = lab.deploy(account).json()
    with services.connect(database[0]) as c:
        c.execute(
            "update gateway.provider_accounts set is_self_hosted = false, plain_http = false,"
            " sign_in_method = 'api_key' where id = %s",
            [account["id"]],
        )
    r = lab.finance.post(
        lab.path + "/hosting-costs",
        json={
            "deployment_id": deployment["id"],
            "starts_at": "2027-01-01T00:00:00Z",
            "ends_at": "2027-01-02T00:00:00Z",
            "servers": "1",
            "cost_usd": "1",
            "source": "manual",
        },
    )
    assert (r.status_code, r.json()["error"]["param"]) == (422, "deployment_id")


# Who may do what, and one company never reaches another's prices ---------------------------------------------------


def test_an_analyst_reads_prices_and_uses_the_calculator_but_changes_nothing(
    lab: Lab, control: Client, services: Services, database: tuple[str, Path]
) -> None:
    lab.allow("test-chat")
    made = lab.price("test-chat", approve=False)
    developer, _ = signed_in_member(control, services, database, lab.id, "analyst")
    assert developer.get(lab.path + "/prices").status_code == 200
    r = developer.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "No"})
    assert r.status_code == 403
    r = developer.post(lab.path + "/prices/import", content="x", headers={"Content-Type": "text/csv"})
    assert r.status_code == 403


def test_another_company_never_reaches_these_prices(
    lab: Lab, control: Client, services: Services, database: tuple[str, Path]
) -> None:
    made = priced(lab)
    waiting = lab.price("test-chat", approve=False, valid_during={"from": later(3)})
    deployment = lab.deploy(lab.account()).json()
    lab.finance.post(
        lab.path + "/hosting-costs",
        json={
            "deployment_id": deployment["id"],
            "starts_at": "2027-01-01T00:00:00Z",
            "ends_at": "2027-01-02T00:00:00Z",
            "servers": "1",
            "cost_usd": "5",
            "source": "manual",
        },
    )
    other = new_org(services, database)
    them, _ = signed_in_member(control, services, database, other, "organization_admin", "finance_admin")
    path = f"/api/v1/organizations/{other}"
    assert [p for p in them.get(path + "/prices").json()["items"] if p["organization_id"] is not None] == []
    assert them.get(path + "/hosting-costs").json()["items"] == []
    for price in (made, waiting):
        for action in ("approve", "decline"):
            r = them.post(path + f"/prices/{price['id']}/{action}", json={"reason": "Mine now"})
            assert r.status_code == 404, (action, r.text)
    r = them.post(path + "/cost-estimate", json={"model_id": lab.model("test-chat")["id"], "quantities": ONE_CALL})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "no_price")  # their contract price is not theirs
    r = them.post(
        path + "/hosting-costs",
        json={
            "deployment_id": deployment["id"],
            "starts_at": "2027-02-01T00:00:00Z",
            "ends_at": "2027-02-02T00:00:00Z",
            "servers": "1",
            "cost_usd": "5",
            "source": "manual",
        },
    )
    assert (r.status_code, r.json()["error"]["param"]) == (422, "deployment_id")
    (count,) = owner_row(
        services, database, "select count(*) from catalog.price_versions where organization_id = %s", [other]
    )
    assert count == 0
    assert uuid.UUID(made["id"])


def test_a_connected_model_with_hosting_costs_is_kept_for_its_costs(lab: Lab) -> None:
    lab.allow("test-chat")
    deployment = lab.deploy(lab.account()).json()
    r = lab.finance.post(
        lab.path + "/hosting-costs",
        json={
            "deployment_id": deployment["id"],
            "starts_at": "2027-01-01T00:00:00Z",
            "ends_at": "2027-01-02T00:00:00Z",
            "servers": "1",
            "cost_usd": "5",
        },
    )
    assert r.status_code == 201, r.text
    removed = lab.admin.delete(lab.path + f"/deployments/{deployment['id']}")
    assert (removed.status_code, removed.json()["error"]["code"]) == (409, "in_use")


# Findings of the review of step 1.16 ------------------------------------------------------------------------------

HEADER = "provider,model,service_tier,basis,from,until,unit,from_input_tokens,usd_per_million,source\n"


def send(lab: Lab, text: str) -> Any:
    return lab.finance.post(lab.path + "/prices/import", content=text, headers={"Content-Type": "text/csv"})


def test_zero_and_tiny_amounts_are_plain_digits_never_exponents(lab: Lab) -> None:
    lab.allow("test-chat")
    lab.price(
        "test-chat",
        lines=[
            {"unit": "input_token", "usd_per_million": "0.10"},
            {"unit": "cached_input_token", "usd_per_million": "0"},
        ],
    )
    tiny = estimate(lab, quantities={"input_token": 1}).json()
    assert (tiny["total_usd"], tiny["per_request_usd"]) == ("0.0000001000", "0.0000001000")
    free = estimate(lab, quantities={"cached_input_token": 5}).json()
    assert free["total_usd"] == "0.0000000000"
    assert free["lines"][0]["usd_per_million"] == "0.00000000"
    listed = own(lab, status="approved")[0]["lines"]
    assert "0.00000000" in {x["usd_per_million"] for x in listed}
    exported = lab.admin.get(lab.path + "/prices", headers={"Accept": "text/csv"}).text
    assert "E-" not in exported


@pytest.mark.parametrize(
    "text",
    [
        HEADER + "test-model,test-chat,,,,,input_token,0,1," + "x" * 140_000 + "\n",  # a field too large
        HEADER.replace("\n", "\r") + "test-model,test-chat,,,,,input_token,0,1,Contract\r",  # old Mac lines
        HEADER + "test-model,test-chat,,,,,input_token,0,1,Con\x00tract\n",  # a NUL in the source
        HEADER + "test-model,test-chat,,,,,input_token,0,1,Con\ttract\n",
    ],
)
def test_a_broken_file_is_refused_plainly(lab: Lab, text: str) -> None:
    lab.allow("test-chat")
    r = send(lab, text)
    assert (r.status_code, r.json()["error"]["code"]) in ((422, "validation_failed"), (413, "file_too_large"))
    assert own(lab) == []


def test_a_reason_has_no_control_characters(lab: Lab) -> None:
    lab.allow("test-chat")
    made = lab.price("test-chat", approve=False)
    r = lab.owner.post(lab.path + f"/prices/{made['id']}/decline", json={"reason": "a\u0000b"})
    assert r.status_code == 422


def test_an_imported_price_keeps_its_end(lab: Lab) -> None:
    lab.allow("test-chat")
    r = send(lab, HEADER + f"test-model,test-chat,,,{later(5)},{later(30)},input_token,0,0.12,Contract 7\n")
    assert r.status_code == 201, r.text
    (made,) = r.json()["items"]
    assert made["valid_during"]["until"] is not None


@pytest.mark.parametrize(
    ("rows", "line"),
    [
        ("test-model,test-chat,,provider_price,,,input_token,0,1,Page\n", "line 2"),
        ("test-model,test-chat,,,2020-01-01T00:00:00+00:00,,input_token,0,1,Old\n", "line 2"),
        ("test-model,test-chat,,,,,input_token,0,1,C\ntest-model,test-chat,,,,,input_token,0,2,C\n", "line 3"),
        ("\n\ntest-model,test-chat,,,,,input_token,0,lots,C\n", "line 4"),
    ],
)
def test_every_wrong_line_of_a_file_is_named(lab: Lab, rows: str, line: str) -> None:
    lab.allow("test-chat")
    r = send(lab, HEADER + rows)
    assert (r.status_code, r.json()["error"]["param"]) == (422, line), r.text


def test_a_cursor_changed_by_hand_is_refused_plainly(lab: Lab) -> None:
    bad = base64.urlsafe_b64encode(json.dumps(["x", "EUR"]).encode()).decode().rstrip("=")
    r = lab.owner.get(REGION + "/exchange-rates", params={"cursor": bad})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "invalid_cursor")
    bad = base64.urlsafe_b64encode(json.dumps(["x", str(uuid.uuid4())]).encode()).decode().rstrip("=")
    r = lab.admin.get(lab.path + "/hosting-costs", params={"cursor": bad})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "invalid_cursor")


def test_hosting_costs_of_one_model_never_overlap(lab: Lab) -> None:
    lab.allow("test-chat")
    deployment = lab.deploy(lab.account()).json()

    def add(starts: str, ends: str) -> Any:
        body = {
            "deployment_id": deployment["id"],
            "starts_at": starts,
            "ends_at": ends,
            "servers": "1",
            "cost_usd": "5",
        }
        return lab.finance.post(lab.path + "/hosting-costs", json=body)

    assert add("2027-01-01T00:00:00Z", "2027-01-03T00:00:00Z").status_code == 201
    r = add("2027-01-02T00:00:00Z", "2027-01-04T00:00:00Z")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "cost_added")
    assert add("2027-01-03T00:00:00Z", "2027-01-04T00:00:00Z").status_code == 201  # the next one may touch it


def test_two_approved_prices_never_overlap(lab: Lab) -> None:
    lab.allow("test-chat")
    lab.price("test-chat", valid_during={"from": later(10)})
    # Open-ended from now, it would cover the one that starts in ten days.
    r = lab.owner.post(lab.path + f"/prices/{lab.price('test-chat', approve=False)['id']}/approve")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "price_overlaps")
