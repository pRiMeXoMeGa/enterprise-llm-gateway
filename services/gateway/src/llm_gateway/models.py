"""The models a caller may use, as listModels and getModel show them.

A model is listed when the caller's project may use it (and not only until a time already past), the key is
not limited to others, it is not retired, and a connected model of an active account serves it here. Only chat
and embedding models are listed: the kinds this API answers. Each appears once, by its name.
"""

from datetime import UTC, datetime
from typing import Any

from llm_gateway.call import Caller
from llm_gateway.published import PublishedSettings

KINDS = ("chat", "embedding")


def usable(published: PublishedSettings, caller: Caller) -> list[dict[str, Any]]:
    release = published.get(caller.organization_id)
    if release is None:
        return []
    snapshot = release.snapshot
    now = datetime.now(UTC)
    project = str(caller.project_id)
    allowed = {
        m["model_id"]
        for m in snapshot.get("project_models", [])
        if m["project_id"] == project and (m["expires_at"] is None or datetime.fromisoformat(m["expires_at"]) > now)
    }
    if caller.model_ids is not None:
        allowed &= {str(m) for m in caller.model_ids}
    served = {d["model_id"] for d in snapshot.get("deployments", [])}
    shown: dict[str, dict[str, Any]] = {}
    for m in snapshot.get("models", []):
        if m["id"] in allowed & served and m["kind"] in KINDS and m["lifecycle"] != "retired":
            shown.setdefault(m["name"], _shown(m))
    return [shown[name] for name in sorted(shown)]


def _shown(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": m["name"],
        "object": "model",
        "created": m["created"],
        "owned_by": "gateway",
        "gateway": {
            "kind": m["kind"],
            "context_tokens": m["context_tokens"],
            "max_output_tokens": m["max_output_tokens"],
            "input_media": m["input_media"],
            "supports_tools": m["supports_tools"],
            "retires_on": m["retires_on"],
        },
    }
