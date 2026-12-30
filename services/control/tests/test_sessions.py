"""Sessions, renewal and devices, used the way the website does: two cookies, nothing in browser storage.

The access cookie lasts 10 minutes. The renewal cookie works once and goes only to the renewal address.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from conftest import (
    GOOD,
    NEW,
    Client,
    Services,
    address,
    at_once,
    confirmed,
    owner_row,
    sign_in,
)
from llm_control.devices import device_name

pytestmark = pytest.mark.services
ACCESS = "__Host-session"
RENEWAL = "__Secure-refresh"
REFRESH = "/api/v1/auth/refresh"
COOKIE_DOMAIN = "testserver.local"  # where the test client keeps cookies for https://testserver


def signed_in(client: TestClient, services: Services, password: str = GOOD) -> str:
    """A new, confirmed person, signed in on this client. Returns the address."""
    email = address()
    confirmed(client, services, email, password)
    assert sign_in(client, email, password).status_code == 200
    return email


def device(control: Client, **settings: str) -> TestClient:
    """Another browser: its own cookies and its own IP address."""
    return control(**settings)


def renewal_cookie(client: TestClient) -> str:
    found = [c for c in client.cookies.jar if c.name == RENEWAL]
    assert len(found) == 1, [c.name for c in client.cookies.jar]
    return str(found[0].value)


def set_cookie_lines(r: Any) -> list[str]:
    return [v for k, v in r.headers.multi_items() if k.lower() == "set-cookie"]


def run_sql(services: Services, database: tuple[str, Path], query: str, params: list[Any]) -> None:
    with services.connect(database[0]) as c:
        c.execute(query.encode(), params)


def session_ids(client: TestClient) -> list[str]:
    r = client.get("/api/v1/me/sessions")
    assert r.status_code == 200, r.text
    return [s["id"] for s in r.json()["items"]]


# The cookies ---------------------------------------------------------------------------------------------------------


def test_sign_in_sets_two_cookies_and_nothing_readable_by_page_scripts(control: Client, services: Services) -> None:
    client, email = control(), address()
    confirmed(client, services, email)
    r = sign_in(client, email)
    assert r.status_code == 200 and r.json() == {"status": "signed_in"}
    lines = {line.split("=", 1)[0]: line.lower() for line in set_cookie_lines(r)}
    assert set(lines) == {ACCESS, RENEWAL}
    access, renewal = lines[ACCESS], lines[RENEWAL]
    for line in (access, renewal):
        assert "httponly" in line and "secure" in line
    assert "path=/;" in access + ";" and "max-age=600" in access and "samesite=lax" in access
    assert f"path={REFRESH}" in renewal and "samesite=strict" in renewal, "the renewal cookie goes nowhere else"
    assert "token" not in r.text, "no token in the answer, so nothing ends up in browser storage"


def test_the_renewal_cookie_is_not_sent_to_other_addresses(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    seen: list[str] = []
    original = client.send

    def spy(request: Any, **kwargs: Any) -> Any:
        seen.append(request.headers.get("cookie", ""))
        return original(request, **kwargs)

    client.send = spy  # type: ignore[method-assign]
    client.get("/api/v1/me")
    assert seen and RENEWAL not in seen[0] and ACCESS in seen[0]


# Renewal -------------------------------------------------------------------------------------------------------------


def test_renewal_gives_new_cookies_and_the_old_token_stops_working(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    old = renewal_cookie(client)
    r = client.post(REFRESH)
    assert r.status_code == 204, r.text
    assert {line.split("=", 1)[0] for line in set_cookie_lines(r)} == {ACCESS, RENEWAL}
    assert renewal_cookie(client) != old
    assert client.get("/api/v1/me").status_code == 200


def test_a_stolen_renewal_token_ends_the_session(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    victim, thief = control(), device(control)
    signed_in(victim, services)
    stolen = renewal_cookie(victim)
    assert victim.post(REFRESH).status_code == 204  # the victim renews: the stolen token is now used
    # More than 10 seconds later, the thief tries the old token.
    run_sql(
        services,
        database,
        "update identity.refresh_tokens set used_at = used_at - interval '11 seconds' where used_at is not null",
        [],
    )
    thief.cookies.set(RENEWAL, stolen, domain=COOKIE_DOMAIN, path=REFRESH)
    r = thief.post(REFRESH)
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_signed_in"
    # The whole session family ends: the victim's newer token and access cookie stop working too.
    assert victim.get("/api/v1/me").status_code == 401
    assert victim.post(REFRESH).status_code == 401
    reason = owner_row(
        services,
        database,
        "select s.end_reason from identity.sessions s join identity.refresh_tokens t on t.session_id = s.id"
        " where t.token_hash = sha256(%s::bytea)",
        [stolen.encode()],
    )[0]
    assert reason == "token_reuse"
    entry = owner_row(
        services,
        database,
        "select count(*) from ops.audit_events where action = 'session.token_reuse'",
        [],
    )[0]
    assert entry >= 1


def test_two_tabs_renewing_at_the_same_moment_both_stay_signed_in(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    codes = sorted(at_once(2, lambda: client.post(REFRESH).status_code))
    assert codes == [204, 409], "one renews; the other is refused without harm"
    # Both tabs share the browser's cookies, which now hold the new ones.
    assert client.get("/api/v1/me").status_code == 200
    assert client.post(REFRESH).status_code == 204
    assert client.get("/api/v1/me").status_code == 200


def test_two_renewals_that_overlap_never_fail(control: Client, services: Services, database: tuple[str, Path]) -> None:
    """Both renewals wait behind a lock on the session, then run one after the other: 204, then 409, never 500."""
    client = control()
    email = signed_in(client, services)
    with services.connect(database[0]) as holder:
        holder.execute("begin")
        holder.execute(
            "select 1 from identity.sessions s join identity.password_logins p on p.user_id = s.user_id"
            " where p.login_email = %s for update of s",
            [email],
        )
        with ThreadPoolExecutor(2) as pool:
            answers = [pool.submit(client.post, REFRESH) for _ in range(2)]
            time.sleep(1)  # both are now waiting for the lock
            holder.execute("rollback")
            codes = sorted(a.result(timeout=30).status_code for a in answers)
    assert codes == [204, 409]
    assert client.get("/api/v1/me").status_code == 200


def test_a_second_use_within_10_seconds_is_refused_without_harm(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    old = renewal_cookie(client)
    assert client.post(REFRESH).status_code == 204
    late = TestClient(client.app, base_url="https://testserver", headers=dict(client.headers))
    late.cookies.set(RENEWAL, old, domain=COOKIE_DOMAIN, path=REFRESH)
    r = late.post(REFRESH)
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_renewed"
    assert set_cookie_lines(r) == [], "the refusal changes no cookie"
    assert client.get("/api/v1/me").status_code == 200, "the session goes on"
    assert client.post(REFRESH).status_code == 204


def test_renewal_without_a_cookie_or_with_a_made_up_one_is_refused(control: Client) -> None:
    client = control()
    assert client.post(REFRESH).json()["error"]["code"] == "not_signed_in"
    client.cookies.set(RENEWAL, "made-up-token", domain=COOKIE_DOMAIN, path=REFRESH)
    assert client.post(REFRESH).status_code == 401


# Time limits ---------------------------------------------------------------------------------------------------------


def test_a_session_ends_after_12_hours_without_use(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    run_sql(
        services,
        database,
        "update identity.sessions set last_used_at = now() - interval '12 hours 1 minute' where user_id ="
        " (select user_id from identity.password_logins where login_email = %s)",
        [email],
    )
    assert client.get("/api/v1/me").status_code == 401
    assert client.post(REFRESH).status_code == 401
    reason = owner_row(
        services,
        database,
        "select s.end_reason from identity.sessions s join identity.password_logins p on p.user_id = s.user_id"
        " where p.login_email = %s",
        [email],
    )[0]
    assert reason == "expired"


def test_a_session_ends_after_30_days_even_when_used(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    run_sql(
        services,
        database,
        "update identity.sessions set created_at = now() - interval '31 days', expires_at = now() - interval '1 day'"
        " where user_id = (select user_id from identity.password_logins where login_email = %s)",
        [email],
    )
    assert client.get("/api/v1/me").status_code == 401
    assert client.post(REFRESH).status_code == 401


def test_both_limits_are_settings(control: Client, services: Services, database: tuple[str, Path]) -> None:
    client = control(SESSION_IDLE_HOURS="1", SESSION_MAX_DAYS="2")
    email = signed_in(client, services)
    hours, days = owner_row(
        services,
        database,
        "select extract(epoch from t.expires_at - t.issued_at) / 3600, extract(epoch from s.expires_at - s.created_at)"
        " / 86400 from identity.sessions s join identity.refresh_tokens t on t.session_id = s.id"
        " join identity.password_logins p on p.user_id = s.user_id where p.login_email = %s",
        [email],
    )
    assert round(float(hours), 2) == 1 and round(float(days), 2) == 2
    run_sql(
        services,
        database,
        "update identity.sessions set last_used_at = now() - interval '61 minutes' where user_id ="
        " (select user_id from identity.password_logins where login_email = %s)",
        [email],
    )
    assert client.get("/api/v1/me").status_code == 401


# Changes only from the website's own address -------------------------------------------------------------------------


@pytest.mark.parametrize("origin", [None, "https://evil.example", "http://uae.example.com", "null"])
def test_a_change_from_another_address_is_refused(control: Client, services: Services, origin: str | None) -> None:
    client = control()
    signed_in(client, services)
    own = client.headers.pop("origin")
    if origin is not None:
        client.headers["origin"] = origin
    for method, path in (("POST", "/api/v1/auth/sign-out"), ("PATCH", "/api/v1/me"), ("DELETE", "/api/v1/me/sessions")):
        r = client.request(method, path, json={"display_name": "Changed"})
        assert r.status_code == 403, (method, path, r.text)
        assert r.json()["error"]["code"] == "wrong_origin"
    sign_up = client.post(
        "/api/v1/auth/sign-up", json={"email": address(), "password": GOOD, "display_name": "Made-up"}
    )
    assert sign_up.status_code == 403, "also before signing in, so nobody is signed in to someone else's account"
    assert client.get("/api/v1/me").status_code == 200, "reading needs no Origin"
    client.headers["origin"] = own
    assert client.patch("/api/v1/me", json={"display_name": "Changed"}).status_code == 200


# My account ----------------------------------------------------------------------------------------------------------


def test_get_me_shows_my_profile_and_no_organization_yet(control: Client, services: Services) -> None:
    client = control()
    email = signed_in(client, services)
    me = client.get("/api/v1/me").json()
    assert me["organizations"] == []
    user = me["user"]
    assert user["contact_email"] == email and user["status"] == "active" and user["display_name"] == "Made-up"
    assert set(user) <= {
        "id",
        "display_name",
        "contact_email",
        "status",
        "time_zone",
        "language",
        "release_notes_email",
        "created_at",
        "last_seen_at",
    }


def test_get_me_shows_my_organizations_with_their_permissions(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    org, project = "7a000000-0000-0000-0000-000000000001", "7a000000-0000-0000-0000-0000000000a1"
    run_sql(
        services,
        database,
        "insert into tenancy.organizations (id, name, slug) values (%s, 'Made-up Northwind', 'made-up-northwind')"
        " on conflict do nothing",
        [org],
    )
    user = owner_row(services, database, "select user_id from identity.password_logins where login_email = %s", [email])
    run_sql(
        services,
        database,
        "insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)",
        [org, user[0]],
    )
    run_sql(
        services,
        database,
        "insert into tenancy.projects (organization_id, id, name, owner_id) values (%s, %s, 'Made-up A', %s)"
        " on conflict do nothing",
        [org, project, user[0]],
    )
    run_sql(
        services,
        database,
        "insert into tenancy.role_assignments (organization_id, user_id, role_code) values (%s, %s, 'finance_admin')",
        [org, user[0]],
    )
    run_sql(
        services,
        database,
        "insert into tenancy.role_assignments (organization_id, user_id, role_code, project_id)"
        " values (%s, %s, 'project_admin', %s)",
        [org, user[0], project],
    )
    (found,) = client.get("/api/v1/me").json()["organizations"]
    expected_org = owner_row(
        services,
        database,
        "select array_agg(permission order by permission) from tenancy.role_permissions"
        " where role_code = 'finance_admin'",
        [],
    )[0]
    expected_project = owner_row(
        services,
        database,
        "select array_agg(permission order by permission) from tenancy.role_permissions"
        " where role_code = 'project_admin'",
        [],
    )[0]
    assert found["id"] == org and found["name"] == "Made-up Northwind"
    assert sorted(found["permissions"]) == expected_org
    assert {k: sorted(v) for k, v in found["project_permissions"].items()} == {project: expected_project}


def test_change_my_name_language_time_zone_and_release_notes_choice(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    signed_in(client, services)
    r = client.patch(
        "/api/v1/me",
        json={"display_name": "Sara Made-up", "language": "en", "time_zone": "Asia/Dubai", "release_notes_email": True},
    )
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("display_name", "language", "time_zone", "release_notes_email")} == {
        "display_name": "Sara Made-up",
        "language": "en",
        "time_zone": "Asia/Dubai",
        "release_notes_email": True,
    }
    assert client.get("/api/v1/me").json()["user"]["time_zone"] == "Asia/Dubai"
    before, after = owner_row(
        services,
        database,
        "select before_value, after_value from ops.audit_events where action = 'me.change'"
        " and resource_id = %s order by position desc limit 1",
        [r.json()["id"]],
    )
    assert before["time_zone"] is None and after["time_zone"] == "Asia/Dubai"
    # Back to the organization's language and time zone.
    assert client.patch("/api/v1/me", json={"language": None, "time_zone": None}).json()["language"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"time_zone": "Mars/Olympus"},
        {"language": "xx"},
        {"language": "english"},
        {"display_name": ""},
        {"display_name": "Bad\nname"},
        {},
        {"contact_email": "someone@else.example"},
        {"status": "active"},
    ],
)
def test_a_wrong_change_is_refused_and_changes_nothing(
    control: Client, services: Services, change: dict[str, Any]
) -> None:
    client = control()
    signed_in(client, services)
    before = client.get("/api/v1/me").json()["user"]
    r = client.patch("/api/v1/me", json=change)
    assert r.status_code == 422, r.text
    assert client.get("/api/v1/me").json()["user"] == before


def test_my_account_needs_a_signed_in_session(control: Client) -> None:
    client = control()
    for method, path in (
        ("GET", "/api/v1/me"),
        ("PATCH", "/api/v1/me"),
        ("POST", "/api/v1/me/password"),
        ("GET", "/api/v1/me/sessions"),
        ("DELETE", "/api/v1/me/sessions"),
        ("DELETE", f"/api/v1/me/sessions/{UUID(int=1)}"),
    ):
        r = client.request(method, path, json={})
        assert r.status_code == 401 and r.json()["error"]["code"] == "not_signed_in", (method, path)


# Changing the password -----------------------------------------------------------------------------------------------


def test_a_password_change_ends_all_other_sessions(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    here, laptop, phone = control(), device(control), device(control)
    email = signed_in(here, services)
    assert sign_in(laptop, email).status_code == 200 and sign_in(phone, email).status_code == 200
    r = here.post("/api/v1/me/password", json={"current_password": GOOD, "new_password": NEW})
    assert r.status_code == 204, r.text
    assert here.get("/api/v1/me").status_code == 200, "this device stays signed in"
    assert here.post(REFRESH).status_code == 204
    for other in (laptop, phone):
        assert other.get("/api/v1/me").status_code == 401
        assert other.post(REFRESH).status_code == 401
    assert sign_in(control(), email, GOOD).status_code == 401 and sign_in(control(), email, NEW).status_code == 200
    reasons = owner_row(
        services,
        database,
        "select array_agg(s.end_reason order by s.created_at) from identity.sessions s"
        " join identity.password_logins p on p.user_id = s.user_id where p.login_email = %s and s.ended_at is not null",
        [email],
    )[0]
    assert reasons == ["password_change", "password_change"]


def test_a_password_change_needs_the_current_password(control: Client, services: Services) -> None:
    client = control()
    email = signed_in(client, services)
    r = client.post("/api/v1/me/password", json={"current_password": "wrong-made-up-guess", "new_password": NEW})
    assert r.status_code == 400 and r.json()["error"]["code"] == "current_password_wrong"
    assert sign_in(control(), email, GOOD).status_code == 200


def test_wrong_current_passwords_are_limited_like_sign_in(control: Client, services: Services) -> None:
    client = control(SIGN_IN_LOCK_AFTER="2")
    email = signed_in(client, services)
    wrong = {"current_password": "wrong-made-up-guess", "new_password": NEW}
    assert [client.post("/api/v1/me/password", json=wrong).status_code for _ in range(3)] == [400, 400, 429]
    assert sign_in(control(), email).status_code == 429, "the same lock as for sign-in"


def test_weak_new_passwords_never_lock_the_person_out(control: Client, services: Services) -> None:
    client = control(SIGN_IN_LOCK_AFTER="2")
    email = signed_in(client, services)
    weak = {"current_password": GOOD, "new_password": "password1234567"}
    assert [client.post("/api/v1/me/password", json=weak).status_code for _ in range(3)] == [422, 422, 422]
    assert sign_in(control(), email).status_code == 200, "the current password was right every time"


def test_wrong_current_passwords_are_slowed_down_like_sign_in(control: Client, services: Services) -> None:
    client = control(SIGN_IN_SLOW_AFTER="2", SIGN_IN_SLOWEST_SECONDS="1")
    signed_in(client, services)
    wrong = {"current_password": "wrong-made-up-guess", "new_password": NEW}
    times = []
    for _ in range(2):
        start = time.perf_counter()
        assert client.post("/api/v1/me/password", json=wrong).status_code == 400
        times.append(time.perf_counter() - start)
    assert times[0] < 0.5 and times[1] >= 1.0, times


def test_a_wrong_current_password_is_recorded_with_the_person_and_session(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    client = control()
    email = signed_in(client, services)
    client.post("/api/v1/me/password", json={"current_password": "wrong-made-up-guess", "new_password": NEW})
    kind, actor, session, succeeded = owner_row(
        services,
        database,
        "select a.actor_kind, a.actor_id = p.user_id, a.session_id is not null, a.succeeded from ops.audit_events a"
        " join identity.password_logins p on p.user_id = a.resource_id::uuid"
        " where a.action = 'me.change_password' and p.login_email = %s",
        [email],
    )
    assert (kind, actor, session, succeeded) == ("user", True, True, False)


def test_a_weak_new_password_is_refused(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    r = client.post("/api/v1/me/password", json={"current_password": GOOD, "new_password": "password1234567"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "password_not_accepted"


# Devices -------------------------------------------------------------------------------------------------------------


def test_done_when_a_session_can_be_seen_and_ended_from_another_device(control: Client, services: Services) -> None:
    """Done when: a session can be seen and ended from another device within one access period."""
    laptop = device(control)
    laptop.headers["user-agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
    email = signed_in(laptop, services)
    phone = device(control)
    phone.headers["user-agent"] = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)"
        " Version/26.1 Mobile/15E148 Safari/604.1"
    )
    assert sign_in(phone, email).status_code == 200

    items = laptop.get("/api/v1/me/sessions").json()["items"]
    assert len(items) == 2
    this, other = sorted(items, key=lambda s: not s["current"])
    assert this["current"] and not other["current"]
    assert this["device_name"] == "Firefox · Windows" and other["device_name"] == "Safari · iPhone"
    assert other["ip_address"] == phone.headers["x-real-ip"]

    assert laptop.delete(f"/api/v1/me/sessions/{other['id']}").status_code == 204
    assert phone.get("/api/v1/me").status_code == 401, "refused at once, not only after 10 minutes"
    assert phone.post(REFRESH).status_code == 401
    assert session_ids(laptop) == [this["id"]], "an ended session leaves the list"
    assert laptop.get("/api/v1/me").status_code == 200


def test_sign_out_of_all_devices_ends_this_one_too(control: Client, services: Services) -> None:
    here, other = control(), device(control)
    email = signed_in(here, services)
    assert sign_in(other, email).status_code == 200
    r = here.delete("/api/v1/me/sessions")
    assert r.status_code == 204
    assert {line.split("=", 1)[0] for line in set_cookie_lines(r)} == {ACCESS, RENEWAL}, "the cookies are removed"
    for client in (here, other):
        assert client.get("/api/v1/me").status_code == 401
        assert client.post(REFRESH).status_code == 401


def test_sign_out_ends_the_renewal_too(control: Client, services: Services) -> None:
    client = control()
    signed_in(client, services)
    old = renewal_cookie(client)
    r = client.post("/api/v1/auth/sign-out")
    assert r.status_code == 204
    assert {line.split("=", 1)[0] for line in set_cookie_lines(r)} == {ACCESS, RENEWAL}
    client.cookies.set(RENEWAL, old, domain=COOKIE_DOMAIN, path=REFRESH)
    assert client.post(REFRESH).status_code == 401


def test_the_device_list_comes_in_pages(control: Client, services: Services) -> None:
    client = control()
    email = signed_in(client, services)
    for _ in range(3):
        assert sign_in(control(), email).status_code == 200
    first = client.get("/api/v1/me/sessions", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get("/api/v1/me/sessions", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 2 and second["next_cursor"] is None
    assert len({s["id"] for s in first["items"] + second["items"]}) == 4


# Customers stay separate: Sara cannot reach Omar's sessions ----------------------------------------------------------


def test_sara_cannot_see_or_end_omars_sessions(control: Client, services: Services) -> None:
    sara, omar = control(), device(control)
    signed_in(sara, services)
    signed_in(omar, services, NEW)
    (omars,) = session_ids(omar)
    assert omars not in session_ids(sara)
    r = sara.delete(f"/api/v1/me/sessions/{omars}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    unknown = sara.delete(f"/api/v1/me/sessions/{UUID(int=7)}")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "not_found"), "the same answer"
    assert sara.delete("/api/v1/me/sessions/not-a-session").status_code == 404
    assert omar.get("/api/v1/me").status_code == 200, "Omar is still signed in"
    sara.delete("/api/v1/me/sessions")
    assert omar.get("/api/v1/me").status_code == 200, "signing out everywhere touches only Sara's devices"


# Nothing secret is stored or logged ----------------------------------------------------------------------------------


def test_no_renewal_token_is_stored_or_logged(
    control: Client, services: Services, database: tuple[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    client = control()
    signed_in(client, services)
    client.post(REFRESH)
    value = renewal_cookie(client)
    access = client.cookies.get(ACCESS)
    assert access
    with services.connect(database[0]) as c:
        everything = " ".join(
            str(row)
            for table in ("identity.sessions", "identity.refresh_tokens", "ops.audit_events")
            for row in c.execute(f"select * from {table}".encode()).fetchall()
        )
    assert value not in everything and access not in everything
    assert value not in caplog.text and access not in caplog.text


# The device name -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0"
            " Safari/537.36",
            "Chrome · Windows",
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0"
            " Safari/537.36 Edg/142.0.0.0",
            "Edge · Windows",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1"
            " Safari/605.1.15",
            "Safari · macOS",
        ),
        ("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", "Firefox · Linux"),
        (
            "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0"
            " Mobile Safari/537.36",
            "Chrome · Android",
        ),
        (
            "Mozilla/5.0 (iPad; CPU OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1"
            " Mobile/15E148 Safari/604.1",
            "Safari · iPad",
        ),
        ("curl/8.17.0", None),
        ("", None),
        (None, None),
    ],
)
def test_the_device_name_is_made_from_the_browser_s_description(agent: str | None, name: str | None) -> None:
    assert device_name(agent) == name


def test_renewal_is_recorded_in_the_audit_log(control: Client, services: Services, database: tuple[str, Path]) -> None:
    client = control()
    email = signed_in(client, services)
    client.post(REFRESH)
    count = owner_row(
        services,
        database,
        "select count(*) from ops.audit_events a join identity.password_logins p on a.actor_id = p.user_id"
        " where a.action = 'session.refresh' and p.login_email = %s and a.session_id is not null",
        [email],
    )[0]
    assert count == 1
