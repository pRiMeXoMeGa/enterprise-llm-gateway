"""The API file and the code agree: every address Control serves is in api/control.openapi.yaml."""

from pathlib import Path

import yaml
from fastapi.routing import APIRoute

from conftest import ROOT, control_env
from llm_control.app import create_app
from llm_control.settings import ControlSettings
from llm_shared.settings import load


def test_every_address_control_serves_is_in_the_api_file(tmp_path: Path) -> None:
    spec = yaml.safe_load((ROOT / "api" / "control.openapi.yaml").read_text(encoding="utf-8"))
    documented = {(m.upper(), path) for path, methods in spec["paths"].items() for m in methods}
    app = create_app(load(ControlSettings, control_env(tmp_path)))
    served = {
        (method, route.path.removeprefix("/api/v1"))
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/")
        for method in route.methods or ()
    }
    assert served, "Control serves at least one API address"
    assert served <= documented, f"Not in the API file: {sorted(served - documented)}"


def test_every_served_operation_has_its_documented_name_and_answer(tmp_path: Path) -> None:
    spec = yaml.safe_load((ROOT / "api" / "control.openapi.yaml").read_text(encoding="utf-8"))
    app = create_app(load(ControlSettings, control_env(tmp_path)))
    wrong = []
    for route in app.routes:
        if not (isinstance(route, APIRoute) and route.path.startswith("/api/v1/")):
            continue
        for method in route.methods or ():
            documented = spec["paths"][route.path.removeprefix("/api/v1")][method.lower()]
            success = next(code for code in documented["responses"] if code != "default")
            if route.name != documented["operationId"] or str(route.status_code or 200) != success:
                wrong.append(f"{method} {route.path}: {route.name} {route.status_code}")
    assert wrong == [], "each address is named after its operationId and answers with its documented code"
