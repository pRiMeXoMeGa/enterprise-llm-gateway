"""Settings of Control, the Worker and the database change step."""

from pathlib import Path

from pydantic import AnyHttpUrl, BaseModel, Field, FilePath, SecretStr, field_validator

from llm_control.mail import MailSettings
from llm_control.throttle import LimitSettings
from llm_shared.secret_store import SecretStoreSettings
from llm_shared.settings import Port, SecretFile, ServiceSettings, TrialSettings, trial_problems
from llm_shared.valkey import ValkeySettings


class DatabaseSettings(BaseModel, frozen=True):
    database_host: str = "postgres"
    database_port: Port = 5432
    database_name: str = "gateway"

    def login(self, user: str, password: SecretStr) -> LoginSettings:
        """The same database, with another of the parts' own logins."""
        return LoginSettings(
            database_host=self.database_host,
            database_port=self.database_port,
            database_name=self.database_name,
            database_user=user,
            database_password=password,
        )


class LoginSettings(DatabaseSettings, frozen=True):
    """One part's own database login."""

    database_user: str
    database_password: SecretFile


class ControlSettings(
    ServiceSettings,
    LoginSettings,
    ValkeySettings,
    MailSettings,
    SecretStoreSettings,
    TrialSettings,
    LimitSettings,
    frozen=True,
):
    port: Port = 8001
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8080")
    database_user: str = "app_control"
    # The platform login, for work across the whole region such as the start check.
    platform_database_password: SecretFile
    # The sign-in login: the only one that sees passwords, sessions and one-time links.
    sign_in_database_password: SecretFile
    # Signs the session cookie. Created at random on the first start.
    session_key: SecretFile
    # A session ends after this many hours without use, and this many days after sign-in in any case.
    session_idle_hours: int = Field(12, ge=1, le=720)
    session_max_days: int = Field(30, ge=1, le=365)
    # true only when Control is reached solely through the website, which passes the caller's IP address.
    trust_proxy: bool = False
    # A bigger list of leaked passwords, one per line, on top of the one inside the product.
    leaked_passwords_file: FilePath | None = None
    # The built-in test model. Empty means it is not used.
    test_model_url: AnyHttpUrl | None = None

    @field_validator("test_model_url", "leaked_passwords_file", mode="before")
    @classmethod
    def empty_means_off(cls, value: object) -> object:
        return None if value == "" else value

    def stand_ins(self) -> list[str]:
        """The built-in stand-ins this copy uses, in the order the trial notice shows them."""
        return [
            name
            for name, used in (
                ("test_model", self.test_model_url is not None),
                ("local_mailbox", self.mail_service == "local"),
                ("local_secret_store", self.secret_store == "local"),  # noqa: S105  (a store kind)
            )
            if used
        ]

    def problems(self) -> list[str]:
        named = {"test_model": "test model", "local_mailbox": "local mailbox"}
        trial = [named[s] for s in self.stand_ins() if s in named]
        return self.mail_problems() + trial_problems(self.environment, self.allow_trial_parts_in_production, trial)


class WorkerSettings(ServiceSettings, LoginSettings, ValkeySettings, frozen=True):
    port: Port = 8002
    database_user: str = "app_worker"


class MigrateSettings(ServiceSettings, DatabaseSettings, frozen=True):
    database_owner: str = "gateway_owner"
    database_owner_password: SecretFile
    migrations_dir: Path = Path("/app/database/migrations")
    logins_dir: Path = Path("/run/secrets/llm")
