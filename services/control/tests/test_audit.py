"""Step 1.11: the audit log. Search it, export it, and check that nobody changed, removed or cut off an entry."""

import csv
import io
import json
import secrets
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import (
    Client,
    Services,
    control_env,
    login_env,
    new_org,
    signed_in_member,
    user_id_of,
)

pytestmark = pytest.mark.services


@pytest.fixture(autouse=True)
def quiet_publisher(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests check how the log is searched, ordered, paged and exported, with a fixed story of entries.
    Publishing settings adds entries of its own in the background, at moments no test can foresee, so it is
    switched off here, in the tests only. test_publishing.py checks that every version leaves its entry."""
    from llm_control.publisher import Publisher

    async def nothing(self: Publisher, sweep_every: float = 0) -> None:
        return None

    monkeypatch.setattr(Publisher, "run", nothing)


ORG = "/api/v1/organizations/{}"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """The separate place that newest fingerprints are copied to: a folder of its own, as by default."""
    found = tmp_path / "audit-fingerprints"
    found.mkdir()
    return found


@pytest.fixture
def control(control: Client, folder: Path) -> Client:
    """Control reading the copied fingerprints from the test's own folder."""
    return lambda **extra: control(**{"AUDIT_FINGERPRINT_FOLDER": str(folder), **extra})


def copy_fingerprints(services: Services, database: tuple[str, Path], folder: Path) -> int:
    """What the Worker does every hour, done now, with the Worker's own login."""
    from llm_control.audit_log import FingerprintFolder, copy_newest_fingerprints
    from llm_control.database import Database
    from llm_control.settings import WorkerSettings
    from llm_shared.settings import load

    name, logins = database
    env = control_env(
        folder.parent / f"worker-{secrets.token_hex(3)}",
        **login_env(services, name),
        DATABASE_PASSWORD_FILE=str(logins / "app_worker"),
        AUDIT_FINGERPRINT_FOLDER=str(folder),
    )
    db = Database(load(WorkerSettings, env), size=1)
    try:
        return copy_newest_fingerprints(db, FingerprintFolder(folder))
    finally:
        db.close()


def without_protection(services: Services, database: tuple[str, Path], statement: str, params: list[Any]) -> None:
    """Someone with full control of the database server changes the log behind the product's back."""
    with services.connect(database[0]) as c, c.transaction():
        c.execute("alter table ops.audit_events disable trigger no_change")
        c.execute(statement, params)
        c.execute("alter table ops.audit_events enable trigger no_change")


def entries(admin: TestClient, org: uuid.UUID, **params: Any) -> list[dict[str, Any]]:
    r = admin.get(ORG.format(org) + "/audit-events", params=params)
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = r.json()["items"]
    return found


def verify(admin: TestClient, org: uuid.UUID) -> dict[str, Any]:
    r = admin.post(ORG.format(org) + "/audit-events/verify")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


@pytest.fixture
def busy(control: Client, services: Services, database: tuple[str, Path]) -> tuple[uuid.UUID, TestClient, str]:
    """An organization whose admin made a few changes: a project, a team and a service account."""
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    me = user_id_of(services, database, email)
    o = ORG.format(org)
    project = admin.post(o + "/projects", json={"name": "Search", "owner_id": me}).json()
    admin.post(o + "/teams", json={"project_id": project["id"], "name": "Maps"})
    admin.post(o + "/service-accounts", json={"project_id": project["id"], "name": "batch", "owner_id": me})
    return org, admin, me


# Searching -------------------------------------------------------------------------------------------------------


def test_the_log_shows_changes_newest_first_and_finds_them_by_person_action_kind_time_and_result(
    busy: tuple[uuid.UUID, TestClient, str], control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = busy
    found = entries(admin, org)
    assert [e["action"] for e in found] == ["service_account.create", "team.create", "project.create"]
    assert [e["position"] for e in found] == sorted((e["position"] for e in found), reverse=True)
    assert all(e["actor_id"] == me and e["is_write"] and e["succeeded"] for e in found)

    assert [e["action"] for e in entries(admin, org, action="team.create")] == ["team.create"]
    assert [e["action"] for e in entries(admin, org, resource_kind="project")] == ["project.create"]
    assert entries(admin, org, actor_id=str(uuid.uuid4())) == []
    assert len(entries(admin, org, actor_id=me)) == 3
    assert entries(admin, org, until="2000-01-01T00:00:00Z") == []
    assert len(entries(admin, org, **{"from": "2000-01-01T00:00:00Z"})) == 3
    assert entries(admin, org, succeeded="false") == []

    page = admin.get(ORG.format(org) + "/audit-events", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = entries(admin, org, limit=2, cursor=page["next_cursor"])
    assert [e["action"] for e in rest] == ["project.create"]


def test_a_made_up_cursor_is_refused_plainly(busy: tuple[uuid.UUID, TestClient, str]) -> None:
    org, admin, _ = busy
    for made_up in ("not-a-cursor", "WyJ4Il0", "W3RydWVd"):  # nonsense, ["x"] and [true]
        r = admin.get(ORG.format(org) + "/audit-events", params={"cursor": made_up})
        assert (r.status_code, r.json()["error"]["param"]) == (400, "cursor"), made_up


def test_a_refused_try_is_written_down_and_reads_show_only_on_request(
    busy: tuple[uuid.UUID, TestClient, str], control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, admin, _ = busy
    analyst, email = signed_in_member(control, services, database, org, "analyst")
    r = analyst.post(
        ORG.format(org) + "/projects", json={"name": "Not mine", "owner_id": user_id_of(services, database, email)}
    )
    assert r.status_code == 403

    refused = entries(admin, org, succeeded="false", include_reads="true")
    assert [(e["action"], e["resource_id"], e["is_write"]) for e in refused] == [
        ("access.refused", "createProject", False)
    ]
    assert refused[0]["actor_id"] == user_id_of(services, database, email)
    assert all(e["is_write"] for e in entries(admin, org))  # changes first: a refused try is no change
    # Someone outside the organization leaves nothing in its log, so nobody can fill another customer's log.
    other = new_org(services, database)
    stranger, _ = signed_in_member(control, services, database, other, "organization_admin")
    assert (
        stranger.post(ORG.format(org) + "/projects", json={"name": "x", "owner_id": str(uuid.uuid4())}).status_code
        == 404
    )
    assert len(entries(admin, org, succeeded="false", include_reads="true")) == 1


def test_secrets_stay_masked_in_before_and_after_values(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = busy
    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.audit_events (organization_id, actor_kind, actor_id, action, is_write, resource_kind,"
            " before_value, after_value) values (%s, 'user', %s, 'made_up.change', true, 'made_up', %s, %s)",
            [
                org,
                me,
                '{"password": "made-up-old", "name": "a"}',
                '{"client_secret": "made-up-new", "token": "x", "name": "b"}',
            ],
        )
    (shown,) = entries(admin, org, action="made_up.change")
    assert shown["before_value"] == {"password": "[removed]", "name": "a"}
    assert shown["after_value"] == {"client_secret": "[removed]", "token": "[removed]", "name": "b"}
    text = admin.get(
        ORG.format(org) + "/audit-events", params={"action": "made_up.change"}, headers={"Accept": "text/csv"}
    ).text
    assert "made-up-old" not in text and "made-up-new" not in text


def test_the_log_is_exported_as_csv_and_the_export_is_written_down(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, me = busy
    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.audit_events (organization_id, actor_kind, actor_id, action, is_write, resource_kind,"
            " reason) values (%s, 'user', %s, 'made_up.note', true, 'made_up', '=HYPERLINK(\"x\")')",
            [org, me],
        )
    r = admin.get(ORG.format(org) + "/audit-events", headers={"Accept": "text/csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [row["action"] for row in rows] == [
        "made_up.note",
        "service_account.create",
        "team.create",
        "project.create",
    ]
    assert rows[0]["reason"] == '\'=HYPERLINK("x")'  # a spreadsheet shows it as text and never runs it
    assert {"position", "happened_at", "actor_id", "before_value", "after_value", "ip_address"} <= set(rows[0])
    exported = entries(admin, org, action="audit.export", include_reads="true")
    assert len(exported) == 1 and exported[0]["is_write"] is False


def test_only_people_who_may_read_the_log_see_it_and_only_their_own_organizations(
    busy: tuple[uuid.UUID, TestClient, str], control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, _, _ = busy
    auditor, _ = signed_in_member(control, services, database, org, "auditor")
    assert len(entries(auditor, org)) >= 3
    analyst, _ = signed_in_member(control, services, database, org, "analyst")
    assert analyst.get(ORG.format(org) + "/audit-events").status_code == 403
    assert analyst.post(ORG.format(org) + "/audit-events/verify").status_code == 403

    other = new_org(services, database)
    other_admin, _ = signed_in_member(control, services, database, other, "organization_admin")
    assert other_admin.get(ORG.format(org) + "/audit-events").status_code == 404
    assert other_admin.post(ORG.format(org) + "/audit-events/verify").status_code == 404
    assert all(e["organization_id"] == str(other) for e in entries(other_admin, other, include_reads="true"))
    assert not any(e["action"] == "project.create" for e in entries(other_admin, other))


# Checking that the log is intact -----------------------------------------------------------------------------------


def test_an_untouched_log_is_intact_and_its_newest_fingerprint_is_copied_every_hour(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], folder: Path
) -> None:
    org, admin, _ = busy
    assert verify(admin, org) | {"last_copied_at": None} == {
        "is_intact": True,
        "first_broken_position": None,
        "entries": 3,
        "last_copied_at": None,
        "copies_late": False,
        "damaged_copies": 0,
    }
    assert copy_fingerprints(services, database, folder) >= 1
    copied = (folder / f"{org}.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(copied) == 1 and '"position": 4' in copied[0]  # the check above is the 4th entry
    assert copy_fingerprints(services, database, folder) >= 0
    assert len((folder / f"{org}.jsonl").read_text(encoding="utf-8").splitlines()) == 1  # nothing new, nothing added
    found = verify(admin, org)
    assert found["is_intact"] and found["last_copied_at"] is not None
    assert (folder / "region.jsonl").exists()  # the region's own log is copied too


def test_a_changed_entry_is_found(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, _ = busy
    without_protection(
        services,
        database,
        'update ops.audit_events set after_value = \'{"name": "Other"}\' where organization_id = %s and position = 2',
        [org],
    )
    assert verify(admin, org)["first_broken_position"] == 2
    assert verify(admin, org)["is_intact"] is False


def test_a_removed_entry_is_found(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    org, admin, _ = busy
    without_protection(
        services, database, "delete from ops.audit_events where organization_id = %s and position = 2", [org]
    )
    found = verify(admin, org)
    assert (found["is_intact"], found["first_broken_position"]) == (False, 2)  # the entry that is missing


def test_a_cut_off_end_is_found_through_the_copied_fingerprint(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], folder: Path
) -> None:
    org, admin, _ = busy
    copy_fingerprints(services, database, folder)
    without_protection(
        services, database, "delete from ops.audit_events where organization_id = %s and position = 3", [org]
    )
    found = verify(admin, org)
    assert (found["is_intact"], found["first_broken_position"]) == (False, 3)


def test_an_end_cut_off_and_written_again_is_found_too(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], folder: Path
) -> None:
    """Someone removes the newest entry and writes a new, valid-looking one in its place."""
    org, admin, me = busy
    copy_fingerprints(services, database, folder)
    without_protection(
        services, database, "delete from ops.audit_events where organization_id = %s and position = 3", [org]
    )
    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.audit_events (organization_id, actor_kind, actor_id, action, is_write, resource_kind)"
            " values (%s, 'user', %s, 'made_up.cover', true, 'made_up')",
            [org, me],
        )
    found = verify(admin, org)
    assert (found["is_intact"], found["first_broken_position"]) == (False, 3)


def test_a_check_of_the_log_is_written_down_as_a_read(busy: tuple[uuid.UUID, TestClient, str]) -> None:
    org, admin, _ = busy
    verify(admin, org)
    checks = entries(admin, org, action="audit.verify", include_reads="true")
    assert len(checks) == 1 and checks[0]["is_write"] is False and checks[0]["after_value"]["is_intact"] is True


def test_the_worker_copies_into_a_folder_that_control_only_reads() -> None:
    import yaml

    from conftest import ROOT

    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert "audit-fingerprints" in compose["volumes"]

    def mount(service: str) -> dict[str, Any]:
        found = [
            v
            for v in compose["services"][service]["volumes"]
            if isinstance(v, dict) and v["source"] == "audit-fingerprints"
        ]
        assert len(found) == 1, service
        return found[0]

    assert not mount("worker").get("read_only", False)
    assert mount("control")["read_only"] is True
    assert mount("worker")["target"] == mount("control")["target"]


# Found by the review of step 1.11 ----------------------------------------------------------------------------------


def test_a_changed_entry_is_found_even_when_the_database_checks_lie(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], folder: Path
) -> None:
    """Someone in full control of the database changes an entry, keeps its fingerprint, and rewrites the checks."""
    org, admin, _ = busy
    copy_fingerprints(services, database, folder)
    with services.connect(database[0]) as c:
        honest = c.execute("select pg_get_functiondef('ops.first_broken_audit_entry(uuid)'::regprocedure)").fetchone()
    assert honest is not None
    try:
        with services.connect(database[0]) as c:
            c.execute(
                "create or replace function ops.first_broken_audit_entry(org uuid) returns table"
                " (broken_position bigint) language sql stable as $$ select 1::bigint where false $$"
            )
        without_protection(
            services,
            database,
            'update ops.audit_events set after_value = \'{"name": "Other"}\''
            " where organization_id = %s and position = 1",
            [org],
        )
        found = verify(admin, org)
        assert (found["is_intact"], found["first_broken_position"]) == (False, 1)
    finally:
        with services.connect(database[0]) as c:
            c.execute(honest[0])


def test_a_damaged_copy_neither_breaks_the_check_nor_stops_other_copies(
    control: Client, services: Services, database: tuple[str, Path], folder: Path
) -> None:
    orgs = sorted([new_org(services, database), new_org(services, database)], key=str)
    admins = []
    for org in orgs:
        admin, email = signed_in_member(control, services, database, org, "organization_admin")
        admin.post(
            ORG.format(org) + "/projects", json={"name": "Search", "owner_id": user_id_of(services, database, email)}
        )
        admins.append(admin)
    copy_fingerprints(services, database, folder)
    with (folder / f"{orgs[0]}.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"position": 9')  # a copy cut off halfway, by a crash or a full disk
    for org, admin in zip(orgs, admins, strict=True):
        admin.post(ORG.format(org) + "/projects", json={"name": "Maps", "owner_id": str(uuid.uuid4())})
        verify(admin, org)
    assert copy_fingerprints(services, database, folder) >= 2
    for org in orgs:
        lines = (folder / f"{org}.jsonl").read_text(encoding="utf-8").splitlines()
        assert json.loads(lines[-1])["position"] > 1, org  # the next copy starts on a line of its own
    found = verify(admins[0], orgs[0])
    assert found["is_intact"] is True and found["damaged_copies"] == 1


def test_a_cursor_with_a_number_too_large_is_refused_plainly(busy: tuple[uuid.UUID, TestClient, str]) -> None:
    import base64

    org, admin, _ = busy
    for number in (2**70, 2**63, -1, 0):
        made_up = base64.urlsafe_b64encode(f"[{number}]".encode()).decode().rstrip("=")
        r = admin.get(ORG.format(org) + "/audit-events", params={"cursor": made_up})
        assert (r.status_code, r.json()["error"]["param"]) == (400, "cursor"), number


def test_a_large_export_comes_in_parts_and_says_where_the_next_starts(
    busy: tuple[uuid.UUID, TestClient, str],
    services: Services,
    database: tuple[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import llm_control.audit_log

    monkeypatch.setattr(llm_control.audit_log, "MOST_EXPORTED", 2)
    org, admin, _ = busy
    csv_only = {"Accept": "text/csv"}
    first = admin.get(ORG.format(org) + "/audit-events", headers=csv_only)
    assert [row["action"] for row in csv.DictReader(io.StringIO(first.text))] == [
        "service_account.create",
        "team.create",
    ]
    cursor = first.headers["x-next-cursor"]
    rest = admin.get(ORG.format(org) + "/audit-events", params={"cursor": cursor}, headers=csv_only)
    assert [row["action"] for row in csv.DictReader(io.StringIO(rest.text))] == ["project.create"]
    assert "x-next-cursor" not in rest.headers


def test_the_same_refused_try_is_written_down_once_a_minute(
    busy: tuple[uuid.UUID, TestClient, str], control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org, admin, _ = busy
    analyst, _ = signed_in_member(control, services, database, org, "analyst")
    for _ in range(5):
        assert analyst.post(ORG.format(org) + "/audit-events/verify").status_code == 403
    assert (
        analyst.post(
            ORG.format(org) + "/projects", json={"name": "Not mine", "owner_id": str(uuid.uuid4())}
        ).status_code
        == 403
    )
    refused = entries(admin, org, action="access.refused", include_reads="true")
    assert sorted(e["resource_id"] for e in refused) == ["createProject", "verifyAudit"]


def test_the_check_says_when_the_copies_are_late(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path], folder: Path
) -> None:
    org, admin, me = busy
    assert verify(admin, org)["copies_late"] is False  # every entry is new: the first copy is not due yet
    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.audit_events (organization_id, happened_at, actor_kind, actor_id, action, is_write,"
            " resource_kind) values (%s, now() - interval '3 hours', 'user', %s, 'made_up.old', true, 'made_up')",
            [org, me],
        )
    assert verify(admin, org)["copies_late"] is True  # nothing copied for 3 hours
    copy_fingerprints(services, database, folder)
    assert verify(admin, org)["copies_late"] is False


def test_writing_an_entry_and_finding_the_newest_ones_do_not_read_the_whole_log(
    busy: tuple[uuid.UUID, TestClient, str], services: Services, database: tuple[str, Path]
) -> None:
    """Each new entry finds the one before it through the index, or writing N entries would take N * N work."""
    org, _, me = busy
    with services.connect(database[0]) as c, c.transaction():
        c.execute("set local enable_seqscan = off")  # only a lookup that can use no index still reads everything
        for kind in (org, None):
            c.execute(
                "insert into ops.audit_events (organization_id, actor_kind, actor_id, action, is_write, resource_kind)"
                " values (%s, 'user', %s, 'made_up.fast', true, 'made_up')",
                [kind, me],
            )
        c.execute("select * from ops.audit_heads()").fetchall()
        row = c.execute(
            "select seq_scan from pg_stat_xact_user_tables where relid = 'ops.audit_events'::regclass"
        ).fetchone()
        assert row is not None and row[0] == 0


def test_one_log_that_cannot_be_copied_does_not_stop_the_others(
    control: Client, services: Services, database: tuple[str, Path], folder: Path
) -> None:
    orgs = sorted([new_org(services, database), new_org(services, database)], key=str)
    for org in orgs:
        admin, email = signed_in_member(control, services, database, org, "organization_admin")
        admin.post(
            ORG.format(org) + "/projects", json={"name": "Search", "owner_id": user_id_of(services, database, email)}
        )
    (folder / f"{orgs[0]}.jsonl").mkdir()  # its copy cannot be written: the first log in the round fails
    assert copy_fingerprints(services, database, folder) >= 1
    assert (folder / f"{orgs[1]}.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (folder / "region.jsonl").exists()
