"""Starts a service: checks its settings, sets up logs, then runs the web server."""

import os
import sys
from collections.abc import Callable

import uvicorn
from fastapi import FastAPI

from llm_shared.logs import configure
from llm_shared.settings import ServiceSettings, SettingsError, StartRefused, load


def serve[T: ServiceSettings](
    service: str,
    model: type[T],
    create: Callable[[T], FastAPI],
    port: Callable[[T], int],
    prepare: Callable[[T], None] | None = None,
) -> None:
    """prepare runs once before the server starts, for checks that need the database."""
    try:
        settings = load(model, os.environ)
    except SettingsError as e:
        print(f"{service}: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    configure(service, settings.log_level)
    if prepare is not None:
        try:
            prepare(settings)
        except StartRefused as e:
            print(f"{service}: {e}", file=sys.stderr)
            raise SystemExit(2) from None
    uvicorn.run(
        create(settings),
        host="0.0.0.0",  # noqa: S104  (inside its own container; only Compose decides what is reachable)
        port=port(settings),
        log_config=None,
        access_log=True,
        server_header=False,
        timeout_keep_alive=75,
        proxy_headers=False,
    )
