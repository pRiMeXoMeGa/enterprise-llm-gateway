"""Settings of Control, the Worker and the database change step."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field, FilePath, SecretStr, field_validator

from llm_control.mail import MailSettings
from llm_control.throttle import LimitSettings
from llm_shared.region import RegionFileError, host_allowed
from llm_shared.secret_store import SecretStoreSettings
from llm_shared.settings import (
    Environment,
    OptionalSecretFile,
    Port,
    SecretFile,
    ServiceSettings,
    TrialSettings,
    trial_problems,
)
from llm_shared.valkey import ValkeySettings, ValkeyUser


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


class MicrosoftSettings(BaseModel, frozen=True):
    """Microsoft company sign-in. Off while microsoft_client_id is empty, so a fresh copy needs no Microsoft account.

    One application in Microsoft Entra serves every organization of the region; each organization then approves
    its own tenants. CONTRIBUTING.md explains how to register it.
    """

    microsoft_client_id: UUID | None = None
    microsoft_client_secret: OptionalSecretFile = None
    # Microsoft's sign-in service. It must be listed in the region file's sign_in_hosts. Tests use a stand-in.
    microsoft_sign_in_address: AnyHttpUrl = AnyHttpUrl("https://login.microsoftonline.com")

    @field_validator("microsoft_client_id", mode="before")
    @classmethod
    def empty_means_no_microsoft(cls, value: object) -> object:
        return None if value == "" else value

    def microsoft_on(self) -> bool:
        return self.microsoft_client_id is not None


class AuditSettings(BaseModel, frozen=True):
    # The separate place that the newest fingerprint of each audit log is copied to every hour. A folder by default:
    # its own volume, which the Worker writes and Control only reads.
    audit_fingerprint_folder: Path = Path("/var/lib/llm-audit")
    # How often the Worker copies them. A check finds the copies late after twice this time.
    audit_copy_seconds: Annotated[int, Field(ge=60, le=86400)] = 3600


class ControlSettings(
    ServiceSettings,
    LoginSettings,
    ValkeySettings,
    MailSettings,
    SecretStoreSettings,
    TrialSettings,
    LimitSettings,
    MicrosoftSettings,
    AuditSettings,
    frozen=True,
):
    port: Port = 8001
    valkey_user: ValkeyUser = "control"
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8080")
    database_user: str = "app_control"
    # The platform login, for work across the whole region such as the start check.
    platform_database_password: SecretFile
    # The sign-in login: the only one that sees passwords, sessions and one-time links.
    sign_in_database_password: SecretFile
    # Signs the session cookie. Created at random on the first start.
    session_key: SecretFile
    # Signs every published settings version. Created on the first start; only Control has it. The Gateway
    # has its public half, so a Gateway copy cannot make a version of its own.
    settings_signing_key: SecretFile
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
        problems = self.mail_problems() + self.microsoft_problems()
        return problems + trial_problems(self.environment, self.allow_trial_parts_in_production, trial)

    def microsoft_problems(self) -> list[str]:
        if not self.microsoft_on():
            return []
        problems = []
        if self.microsoft_client_secret is None:
            problems.append(
                "MICROSOFT_CLIENT_ID is set, so MICROSOFT_CLIENT_SECRET_FILE must name the file with its secret."
            )
        address = self.microsoft_sign_in_address
        try:
            region = self.region_settings()
        except RegionFileError:
            return problems  # the region check already names this problem
        if not host_allowed(address.host or "", region.sign_in_hosts):
            problems.append(
                f"MICROSOFT_SIGN_IN_ADDRESS points at {address.host!r}, which is not in the {region.name} region"
                " file's sign_in_hosts. Microsoft sign-in may call only the sign-in addresses the region allows."
            )
        if self.environment is Environment.PRODUCTION and address.scheme != "https":
            problems.append("MICROSOFT_SIGN_IN_ADDRESS must start with https:// in production.")
        return problems


class WorkerSettings(ServiceSettings, LoginSettings, ValkeySettings, AuditSettings, frozen=True):
    port: Port = 8002
    valkey_user: ValkeyUser = "worker"
    database_user: str = "app_worker"


class MigrateSettings(ServiceSettings, DatabaseSettings, frozen=True):
    database_owner: str = "gateway_owner"
    database_owner_password: SecretFile
    migrations_dir: Path = Path("/app/database/migrations")
    logins_dir: Path = Path("/run/secrets/llm")
