"""Reads settings from the environment, checks all of them at start, and names every one that needs fixing.

A field called `port` is read from PORT. A secret is never read from the environment itself: a field typed
`SecretFile` and called `database_password` is read from the file named by DATABASE_PASSWORD_FILE.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

from pydantic import AnyHttpUrl, BaseModel, Field, SecretStr, ValidationError, field_validator
from pydantic_core import ErrorDetails

from llm_shared.region import (
    Region,
    RegionFileError,
    address_problems,
    load_region,
    same_origin,
    service_addresses,
)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class _FromFile:
    """Marks a setting whose value comes from a file, so it never sits in the environment or in logs."""


@dataclass(frozen=True)
class NeededUnless:
    """Marks an optional secret that is needed unless another setting has this value: the local store's key is
    needed unless the secrets are in a cloud vault."""

    setting: str
    value: str


Port = Annotated[int, Field(ge=1, le=65535)]
SecretFile = Annotated[SecretStr, _FromFile()]
# A secret that may be left out, such as the password of a mail service that needs none.
OptionalSecretFile = Annotated[SecretStr | None, _FromFile()]


class ServiceSettings(BaseModel, frozen=True):
    """Settings every service has."""

    environment: Environment = Environment.DEVELOPMENT
    region: Annotated[str, Field(pattern=r"^[a-z]{2,12}$")] = "uae"
    # Empty means the region's own file in llm_shared/regions.
    region_file: Path | None = None
    log_level: LogLevel = LogLevel.INFO

    @field_validator("region_file", mode="before")
    @classmethod
    def empty_means_built_in(cls, value: object) -> object:
        return None if value == "" else value

    def problems(self) -> list[str]:
        """Problems that only show when several settings are seen together. Each service adds its own."""
        return []

    def region_settings(self) -> Region:
        return load_region(self.region, self.region_file)

    def region_problems(self) -> list[str]:
        """The start check: every address this part uses must belong to its region."""
        try:
            region = self.region_settings()
        except RegionFileError as e:
            return [str(e)]
        problems = address_problems(region, service_addresses(self))
        public = getattr(self, "public_url", None)
        production = self.environment is Environment.PRODUCTION
        if production and isinstance(public, AnyHttpUrl) and not same_origin(public, region.web_address):
            problems.append(
                f"PUBLIC_URL is {public}, but the {region.name} region file gives {region.web_address} as its web"
                " address. Set your own address in your own region file, named by REGION_FILE."
            )
        return problems


class SettingsError(Exception):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        count = f"{len(problems)} setting" + ("s need" if len(problems) > 1 else " needs")
        super().__init__(
            "\n".join([f"The service cannot start, because {count} fixing:", *(f"- {p}" for p in problems)])
        )


def _is_secret(field: Any) -> bool:
    return any(isinstance(m, _FromFile) for m in field.metadata)


def _read_secret(variable: str, env: Mapping[str, str]) -> tuple[str | None, str | None]:
    """Returns the secret, or a problem."""
    path = env.get(variable)
    if not path:
        return None, f"{variable} is not set. It must name a file that holds the secret."
    file = Path(path)
    if not file.is_file():
        return None, f"{variable} names a file that does not exist: {path}"
    value = file.read_text(encoding="utf-8").strip()
    if not value:
        return None, f"{variable} names an empty file."
    return value, None


def _plain(variable: str, error: ErrorDetails, secret: bool) -> str:
    got = "" if secret else f" (got {error['input']!r})"
    context = error.get("ctx", {})
    match error["type"]:
        case "int_parsing" | "int_type" | "int_from_float":
            return f"{variable} must be a whole number{got}."
        case "less_than_equal":
            return f"{variable} must be at most {context['le']}{got}."
        case "greater_than_equal":
            return f"{variable} must be at least {context['ge']}{got}."
        case "enum":
            return f"{variable} must be one of: {context['expected'].replace("'", '').replace(' or ', ', ')}{got}."
        case "url_parsing" | "url_scheme" | "url_type":
            return f"{variable} must be a web address that starts with http:// or https://{got}."
        case "bool_parsing" | "bool_type":
            return f"{variable} must be true or false{got}."
        case "string_pattern_mismatch":
            return f"{variable} has the wrong form{got}."
        case _:
            return f"{variable} is wrong: {error['msg']}{got}."


def load[T: BaseModel](model: type[T], env: Mapping[str, str]) -> T:
    """Builds the settings, or raises SettingsError listing every problem in the order of the fields."""
    values: dict[str, Any] = {}
    problems: dict[str, str] = {}
    for name, field in model.model_fields.items():
        variable = name.upper() + ("_FILE" if _is_secret(field) else "")
        if _is_secret(field) and not env.get(variable) and not field.is_required():
            unless = [m for m in field.metadata if isinstance(m, NeededUnless)]
            if not unless or any(env.get(m.setting.upper()) == m.value for m in unless):
                continue
        if _is_secret(field):
            value, problem = _read_secret(variable, env)
            if problem:
                problems[name] = problem
            else:
                values[name] = value
        elif variable in env:
            values[name] = env[variable]
    try:
        settings = model.model_validate(values)
    except ValidationError as e:
        for error in e.errors():
            if not error["loc"]:  # a check of the settings together: its message names the settings
                problems.setdefault("", str(error["msg"]).removeprefix("Value error, "))
                continue
            name = str(error["loc"][0])
            secret = _is_secret(model.model_fields[name])
            problems.setdefault(name, _plain(name.upper() + ("_FILE" if secret else ""), error, secret))
    if problems:
        raise SettingsError([problems[n] for n in [*model.model_fields, ""] if n in problems])
    if isinstance(settings, ServiceSettings) and (together := settings.region_problems() + settings.problems()):
        raise SettingsError(together)
    return settings


class StartRefused(Exception):
    """A check after the settings, such as the database's region row, stops the start."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(["The service cannot start:", *(f"- {p}" for p in problems)]))


class TrialSettings(BaseModel, frozen=True):
    """The built-in test model and local mailbox are for trying the product, never for real use."""

    allow_trial_parts_in_production: bool = False


def trial_problems(environment: Environment, allowed: bool, in_use: list[str]) -> list[str]:
    if environment is not Environment.PRODUCTION or allowed or not in_use:
        return []
    many = len(in_use) > 1
    return [
        f"ENVIRONMENT is production, but the {' and the '.join(in_use)} {'are' if many else 'is'} still on. "
        f"Replace {'them' if many else 'it'} with real services, or set ALLOW_TRIAL_PARTS_IN_PRODUCTION=true"
        " if this is on purpose."
    ]
