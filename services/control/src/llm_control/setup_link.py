"""Prints the link for the first setup of a new region. It works once, for one hour.

Run on the server:  docker compose exec control python -m llm_control.setup_link

It refuses once a platform owner exists. The link is printed here only: it is never logged or mailed.
"""

import os
import sys
from datetime import timedelta

from llm_control.accounts import Accounts
from llm_control.database import Database
from llm_control.first_setup import FirstSetup
from llm_control.second_steps import SecondSteps
from llm_control.sessions import SessionLimits
from llm_control.settings import ControlSettings
from llm_shared.secret_store import open_store
from llm_shared.settings import load


def main(settings: ControlSettings) -> int:
    db = Database(settings.login("app_sign_in", settings.sign_in_database_password), size=1)
    try:
        limits = SessionLimits(timedelta(hours=settings.session_idle_hours), timedelta(days=settings.session_max_days))
        region = settings.region_settings().name
        steps = SecondSteps(db, open_store(settings, writable=False), region)
        token = FirstSetup(db, Accounts(db, limits, steps), limits, region).new_link()
    finally:
        db.close()
    if token is None:
        print("This region already has a platform owner, so no setup link was made.", file=sys.stderr)
        return 1
    site = str(settings.public_url).rstrip("/")
    print(f"Open this link to set up the region. It works once, for one hour:\n\n{site}/setup#token={token}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(load(ControlSettings, os.environ)))
