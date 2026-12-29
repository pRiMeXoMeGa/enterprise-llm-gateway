"""Settings of Control, the Worker and the database change step."""

from pathlib import Path

from pydantic import AnyHttpUrl, BaseModel

from llm_shared.settings import Port, SecretFile, ServiceSettings
from llm_shared.valkey import ValkeySettings


class DatabaseSettings(BaseModel, frozen=True):
    database_host: str = "postgres"
    database_port: Port = 5432
    database_name: str = "gateway"


class LoginSettings(DatabaseSettings, frozen=True):
    """One part's own database login."""

    database_user: str
    database_password: SecretFile


class ControlSettings(ServiceSettings, LoginSettings, ValkeySettings, frozen=True):
    port: Port = 8001
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8080")
    database_user: str = "app_control"


class WorkerSettings(ServiceSettings, LoginSettings, ValkeySettings, frozen=True):
    port: Port = 8002
    database_user: str = "app_worker"


class MigrateSettings(ServiceSettings, DatabaseSettings, frozen=True):
    database_owner: str = "gateway_owner"
    database_owner_password: SecretFile
    migrations_dir: Path = Path("/app/database/migrations")
    logins_dir: Path = Path("/run/secrets/llm")
