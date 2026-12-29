"""The API file and the code agree: every address Control serves is in api/control.openapi.yaml."""

import base64
from pathlib import Path

import yaml
from fastapi.routing import APIRoute

from conftest import ROOT, write_secret
from llm_control.app import create_app
from llm_control.settings import ControlSettings
from llm_shared.secret_store import new_key
from llm_shared.settings import load


def test_every_address_control_serves_is_in_the_api_file(tmp_path: Path) -> None:
    spec = yaml.safe_load((ROOT / "api" / "control.openapi.yaml").read_text(encoding="utf-8"))
    documented = {(m.upper(), path) for path, methods in spec["paths"].items() for m in methods}
    env = {
        "VALKEY_PASSWORD_FILE": write_secret(tmp_path, "v", "x"),
        "DATABASE_PASSWORD_FILE": write_secret(tmp_path, "d", "y"),
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "k", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
    }
    app = create_app(load(ControlSettings, env))
    served = {
        (method, route.path.removeprefix("/api/v1"))
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/")
        for method in route.methods or ()
    }
    assert served, "Control serves at least one API address"
    assert served <= documented, f"Not in the API file: {sorted(served - documented)}"
