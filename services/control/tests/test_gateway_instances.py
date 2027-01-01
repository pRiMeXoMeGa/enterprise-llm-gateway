"""Step 1.17: the Worker writes down which settings each Gateway copy uses, and raises an alert for a refused one."""

import asyncio
import json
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
