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
