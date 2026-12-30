"""Run with: python -m llm_control"""

from llm_control.app import create_app
from llm_control.database import Database, Unreachable
from llm_control.region_check import check_region
from llm_control.settings import ControlSettings
from llm_shared.serve import serve
from llm_shared.settings import StartRefused


def prepare(settings: ControlSettings) -> None:
    db = Database(settings.login("app_platform", settings.platform_database_password), size=1)
    try:
        check_region(db, settings.region_settings(), settings.public_url, trial=settings.test_model_url is not None)
    except Unreachable:
        raise StartRefused(["The database cannot be reached with the platform login. Is it running?"]) from None
    finally:
        db.close()


serve("control", ControlSettings, create_app, lambda s: s.port, prepare)
