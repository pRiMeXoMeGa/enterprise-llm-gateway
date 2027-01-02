"""Step 1.17: the Worker writes down which settings each Gateway copy uses, and raises an alert for a refused one."""

import asyncio
import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from redis.asyncio import Redis

from conftest import Lab, Services, login_env, owner_row, write_secret
from llm_control.database import Database
from llm_control.settings import WorkerSettings
from llm_control.worker.instances import REFUSED, InstanceReports
from llm_shared.published_settings import instance_key
from llm_shared.settings import load

pytestmark = pytest.mark.services


type Report = Callable[[str, dict[str, Any]], None]


@pytest.fixture
def report(services: Services, database: tuple[str, Path], tmp_path: Path) -> Iterator[Report]:
    """Puts one copy's report in Valkey, as the Gateway does, and lets a new Worker copy it once."""
    name, logins = database
    env = {
        **login_env(services, name),
        "DATABASE_PASSWORD_FILE": str(logins / "app_worker"),
        "VALKEY_USER": "default",
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "valkey", services.valkey_password),
    }
    db = Database(load(WorkerSettings, env))

    def put(instance: str, body: dict[str, Any]) -> None:
        async def run() -> None:
            r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
            try:
                await r.set(instance_key(instance), json.dumps(body), ex=60)
                await InstanceReports(db).copy(r)
            finally:
                await r.aclose()

        asyncio.run(run())

    yield put
    db.close()


def test_each_copy_is_written_down_with_the_version_it_uses(lab: Lab, services: Services, report: Report) -> None:
    name = "gateway-" + uuid.uuid4().hex[:8]
    report(name, {"versions": {str(lab.id): 3}, "refused": {}})
    report(name, {"versions": {str(lab.id): 3}, "refused": {}})  # nothing new: nothing written
    report(name, {"versions": {str(lab.id): 4}, "refused": {}})
    found = lab.admin.get(lab.path + "/gateway-instances").json()["items"]
    mine = [i for i in found if i["instance_name"] == name]
    assert [(i["settings_version"]) for i in mine] == [4]
    (entries,) = owner_row(
        services,
        lab.database,
        "select count(*) from ops.audit_events where organization_id = %s and action = 'gateway.settings_in_use'"
        " and resource_id = %s",
        [lab.id, name],
    )
    assert entries == 2  # version 3, then version 4


def test_a_refused_version_raises_one_alert(lab: Lab, services: Services, report: Report) -> None:
    name = "gateway-" + uuid.uuid4().hex[:8]
    refused = {str(lab.id): {"version": 7, "reason": "The signature does not match the settings."}}
    for _ in range(2):
        report(name, {"versions": {str(lab.id): 6}, "refused": refused})
    (alerts,) = owner_row(
        services,
        lab.database,
        "select count(*) from ops.alerts where organization_id = %s and title = %s and details->>'instance' = %s",
        [lab.id, REFUSED, name],
    )
    assert alerts == 1


def test_a_report_about_an_unknown_company_changes_nothing(lab: Lab, services: Services, report: Report) -> None:
    name = "gateway-" + uuid.uuid4().hex[:8]
    report(name, {"versions": {str(uuid.uuid4()): 1, "not-an-id": 2}, "refused": {}})
    (rows,) = owner_row(
        services, lab.database, "select count(*) from ops.gateway_instances where instance_name = %s", [name]
    )
    assert rows == 0


def test_a_broken_report_does_not_stop_the_others_being_written_down(
    lab: Lab, services: Services, report: Report
) -> None:
    broken, good = "gateway-a" + uuid.uuid4().hex[:8], "gateway-z" + uuid.uuid4().hex[:8]
    report(broken, {"versions": [1, 2], "refused": "x"})
    report(broken, {"versions": {str(lab.id): 2**70}, "refused": {}})
    report(good, {"versions": {str(lab.id): 5}, "refused": {}})
    (rows,) = owner_row(
        services, lab.database, "select count(*) from ops.gateway_instances where instance_name = %s", [good]
    )
    assert rows == 1


def test_a_new_version_waits_for_a_change_to_the_company_instead_of_deadlocking(
    lab: Lab, services: Services, report: Report
) -> None:
    """Found in a fresh copy's logs: the Worker locked the audit log and then the company, while a change to the
    company's models locked the company and then the audit log. Each waited for the other."""
    name = "gateway-" + uuid.uuid4().hex[:8]
    report(name, {"versions": {str(lab.id): 3}, "refused": {}})
    with services.connect(lab.database[0]) as change, services.connect(lab.database[0]) as look:
        with change.transaction():
            change.execute("select from tenancy.organizations where id = %s for update", [lab.id])
            worker = threading.Thread(target=report, args=(name, {"versions": {str(lab.id): 4}, "refused": {}}))
            worker.start()
            for _ in range(100):  # until the Worker waits for a lock
                waiting = look.execute(
                    "select count(*) from pg_stat_activity where datname = current_database()"
                    " and wait_event_type = 'Lock' and pid <> %s",
                    [change.info.backend_pid],
                ).fetchone()
                if waiting and waiting[0]:
                    break
                time.sleep(0.05)
            else:
                pytest.fail("The Worker never waited for the change, so this test proved nothing.")
            time.sleep(0.2)
            change.execute(
                "insert into ops.audit_events (organization_id, actor_kind, action, is_write, resource_kind)"
                " values (%s, 'system', 'test.models_changed', true, 'organization')",
                [lab.id],
            )
        worker.join(timeout=30)
    (version,) = owner_row(
        services,
        lab.database,
        "select settings_version from ops.gateway_instances where instance_name = %s",
        [name],
    )
    assert version == 4
