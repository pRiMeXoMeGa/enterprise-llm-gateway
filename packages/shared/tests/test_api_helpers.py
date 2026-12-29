"""Helpers every API operation uses: IDs, pages of results, change protection and the common error shape."""

import base64
import uuid
from typing import Annotated

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from pydantic import BaseModel

from llm_shared.errors import ApiError, install_error_handlers
from llm_shared.etag import etag_of, require_match
from llm_shared.ids import new_id
from llm_shared.logs import RequestIdMiddleware
from llm_shared.pages import DEFAULT_LIMIT, Cursor, Limit, decode_cursor, encode_cursor, page

# IDs ---------------------------------------------------------------------------------------------------------


def test_new_ids_are_version_7_and_sort_by_time() -> None:
    ids = [new_id() for _ in range(50)]
    assert all(i.version == 7 for i in ids)
    assert ids == sorted(ids) and len(set(ids)) == 50


# Pages -------------------------------------------------------------------------------------------------------

ROWS: list[dict[str, str | int]] = [{"id": i, "name": f"Project {i:03}"} for i in range(1, 8)]


def test_a_full_page_points_to_the_next() -> None:
    first = page(ROWS[:4], 3, lambda r: [r["name"], r["id"]])
    assert [r["id"] for r in first.items] == [1, 2, 3]
    assert decode_cursor(first.next_cursor, 2) == ["Project 003", 3]


def test_the_last_page_has_no_cursor() -> None:
    assert page(ROWS[:3], 3, lambda r: [r["id"]]).next_cursor is None
    assert page([], 3, lambda r: [r["id"]]).body() == {"items": [], "next_cursor": None}


@pytest.mark.parametrize(
    "cursor", ["not-a-cursor", "!!", encode_cursor(["one"]), base64.urlsafe_b64encode(b'[{"a":1},2]').decode()]
)
def test_a_wrong_cursor_is_refused(cursor: str) -> None:
    with pytest.raises(ApiError) as caught:
        decode_cursor(cursor, 2)
    assert (caught.value.status, caught.value.code, caught.value.param) == (400, "invalid_cursor", "cursor")


def test_no_cursor_means_the_first_page() -> None:
    assert decode_cursor(None, 2) is None


# Change protection ----------------------------------------------------------------------------------------------

RECORD = {"id": "0190a8f4-0000-7000-8000-000000000001", "name": "Support bot", "budget": "120.50"}


def test_the_etag_follows_the_record() -> None:
    assert etag_of(RECORD) == etag_of(dict(reversed(RECORD.items()))), "the order of fields does not matter"
    assert etag_of(RECORD) != etag_of({**RECORD, "budget": "120.51"})
    assert etag_of(RECORD).startswith('"') and etag_of(RECORD).endswith('"')


def test_a_change_with_the_right_etag_is_accepted() -> None:
    require_match(etag_of(RECORD), RECORD)


@pytest.mark.parametrize(
    ("sent", "status", "code"),
    [
        (None, 428, "if_match_required"),
        ("", 428, "if_match_required"),
        ('"0000"', 412, "changed_by_someone_else"),
        ("*", 412, "changed_by_someone_else"),
        ("W/" + etag_of(RECORD), 412, "changed_by_someone_else"),
    ],
)
def test_a_change_with_a_missing_or_old_etag_is_refused(sent: str | None, status: int, code: str) -> None:
    with pytest.raises(ApiError) as caught:
        require_match(sent, RECORD)
    assert (caught.value.status, caught.value.code) == (status, code)


# Errors ----------------------------------------------------------------------------------------------------------


class Body(BaseModel):
    name: str
    count: int


def api() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/projects")
    def projects(limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None) -> dict[str, object]:
        decode_cursor(cursor, 1)
        return {"limit": limit}

    @app.post("/projects")
    def create(body: Body) -> Body:
        return body

    @app.patch("/projects/1")
    def change(if_match: Annotated[str | None, Header()] = None) -> dict[str, str]:
        require_match(if_match, RECORD)
        return {"status": "changed"}

    @app.get("/broken")
    def broken() -> None:
        raise RuntimeError("password=made-up-secret at db.internal.example")

    app.add_middleware(RequestIdMiddleware)
    return TestClient(app, raise_server_exceptions=False)


def check_shape(reply_json: dict[str, object], rid: str) -> dict[str, object]:
    error = reply_json["error"]
    assert isinstance(error, dict)
    assert {"message", "type", "param", "code"} <= error.keys()
    assert error["request_id"] == rid
    return error


def test_pages_use_the_agreed_limits() -> None:
    client = api()
    assert client.get("/projects").json() == {"limit": 50}
    assert client.get("/projects?limit=200").json() == {"limit": 200}
    for wrong in ("0", "201", "many"):
        reply = client.get(f"/projects?limit={wrong}")
        assert reply.status_code == 422
        fields = check_shape(reply.json(), reply.headers["x-request-id"])["fields"]
        assert isinstance(fields, dict) and fields.keys() == {"limit"}


def test_our_own_errors_keep_their_code() -> None:
    reply = api().get("/projects?cursor=bad")
    error = check_shape(reply.json(), reply.headers["x-request-id"])
    assert reply.status_code == 400 and error["code"] == "invalid_cursor" and error["param"] == "cursor"
    assert error["type"] == "invalid_request_error"


def test_wrong_input_names_each_field_without_repeating_the_value() -> None:
    reply = api().post("/projects", json={"name": "made-up-secret-value", "count": "made-up-secret-value"})
    error = check_shape(reply.json(), reply.headers["x-request-id"])
    assert reply.status_code == 422 and error["code"] == "invalid_request"
    assert error["fields"] == {"count": "Input should be a valid integer, unable to parse string as an integer"}
    assert "made-up-secret-value" not in reply.text


def test_change_protection_answers_412_and_428() -> None:
    client = api()
    assert client.patch("/projects/1").status_code == 428
    assert client.patch("/projects/1", headers={"If-Match": '"old"'}).status_code == 412
    assert client.patch("/projects/1", headers={"If-Match": etag_of(RECORD)}).json() == {"status": "changed"}


def test_an_unknown_address_has_the_same_shape() -> None:
    reply = api().get("/nothing-here")
    assert reply.status_code == 404
    assert check_shape(reply.json(), reply.headers["x-request-id"])["code"] == "not_found"


def test_an_unexpected_failure_says_nothing_about_the_inside(capsys: pytest.CaptureFixture[str]) -> None:
    rid = str(uuid.uuid7())
    reply = api().get("/broken", headers={"x-request-id": rid})
    error = check_shape(reply.json(), rid)
    assert reply.status_code == 500 and error["code"] == "internal_error" and error["type"] == "server_error"
    assert reply.headers.get_list("x-request-id") == [rid], "the ID is sent once"
    assert "made-up-secret" not in reply.text and "db.internal" not in reply.text
