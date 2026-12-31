"""The region this copy serves, from its settings file, and the start check that keeps data inside it.

Each region has one file in llm_shared/regions. A deployment may use its own file with REGION_FILE, for
example to list the exact addresses of its database and mail server.

An address is allowed when it is listed exactly, when it ends with a listed "*.suffix", or when it is a
name inside the copy's own private network: localhost, a loopback address, or one word without dots,
such as the Compose name "postgres". Anything else stops the start.
"""

import ipaddress
import re
import socket
import tomllib
from datetime import date
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, BaseModel, Field, ValidationError, field_validator

REGIONS_DIR = Path(__file__).parent / "regions"
# The place of the built-in test model. It exists only in trial mode, in every region.
TRIAL_LOCATION = "this-computer"

Host = Annotated[str, Field(pattern=r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")]


class ApprovedLocation(BaseModel, frozen=True):
    code: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
    description: str
    checked_at: date
    source_url: AnyHttpUrl


class Region(BaseModel, frozen=True, extra="forbid"):
    name: Annotated[str, Field(pattern=r"^[a-z]{2,12}$")]
    web_address: AnyHttpUrl
    time_zone: str
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    language: Annotated[str, Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")]
    approved_locations: list[ApprovedLocation]
    # The copy's own database, fast store, mail server and secret store, beyond names in its private network.
    service_hosts: list[Host] = []
    # AI providers that process requests inside this region.
    provider_hosts: list[Host]
    # Company sign-in services that may be called, only to sign people in: no prompt or usage ever goes there.
    sign_in_hosts: list[Host] = []
    # Services whose short-lived tokens applications sign in with (workload identities). The Gateway fetches only
    # their signing keys: no prompt or usage ever goes there. A name inside the private network does not count.
    token_issuer_hosts: list[Host] = []

    @field_validator("token_issuer_hosts")
    @classmethod
    def public_issuers(cls, hosts: list[str]) -> list[str]:
        for host in hosts:
            if not may_issue_tokens(host.removeprefix("*.")):
                raise ValueError(f"{host} is inside the private network or an address, not a token issuer")
        return hosts

    def location_codes(self) -> set[str]:
        return {loc.code for loc in self.approved_locations}


class RegionFileError(Exception):
    pass


def region_file(name: str, given: Path | None = None) -> Path:
    return given if given is not None else REGIONS_DIR / f"{name}.toml"


def load_region(name: str, given: Path | None = None) -> Region:
    """Reads the region file, or raises RegionFileError in plain words."""
    path = region_file(name, given)
    if not path.is_file():
        known = ", ".join(sorted(p.stem for p in REGIONS_DIR.glob("*.toml")))
        if given is not None:
            raise RegionFileError(f"REGION_FILE names a file that does not exist: {path}")
        raise RegionFileError(f"REGION is {name!r}, but there is no settings file for it. Known regions: {known}.")
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
        region = Region.model_validate(data)
    except tomllib.TOMLDecodeError as e:
        raise RegionFileError(f"The region file {path.name} cannot be read: {e}.") from None
    except ValidationError as e:
        fields = ", ".join(sorted({".".join(str(p) for p in err["loc"]) for err in e.errors()}))
        raise RegionFileError(f"The region file {path.name} has wrong or missing values: {fields}.") from None
    if region.name != name:
        raise RegionFileError(f"REGION is {name!r}, but the region file {path.name} describes {region.name!r}.")
    return region


# One word of letters, digits and hyphens, as a network name may be.
_NETWORK_NAME = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")
# A number, written in decimal, octal or hex, which systems read as an IPv4 address.
_NUMBER = re.compile(r"0x[0-9a-f]*|[0-9]+")


def _as_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """The address that the system makes of a short or unusual IPv4 form, such as 134744072 or 0x8080808."""
    try:
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except OSError, ValueError:
        return None


def is_private_name(host: str) -> bool:
    """A name inside the copy's own network: localhost, a loopback address, or one word without dots.

    A word made only of a number is an IP address in disguise, and counts as one.
    """
    host = host.lower().strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if (number := _as_ipv4(host)) is not None:
        return number.is_loopback
    return _NETWORK_NAME.fullmatch(host) is not None and _NUMBER.fullmatch(host) is None


def without_port(host: str) -> str:
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def listed_exactly(host: str, listed: list[str]) -> bool:
    """host is named in the list, exactly or by a "*.suffix": never just because it is a private name."""
    host = host.strip().lower().rstrip(".")
    for entry in listed:
        if entry.startswith("*."):
            if host.endswith(entry[1:]) and len(host) > len(entry) - 1:
                return True
        elif host == entry:
            return True
    return False


def is_address(host: str) -> bool:
    """An IP address, also in a short or unusual form, rather than a name."""
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return _as_ipv4(host) is not None
    return True


def may_issue_tokens(host: str) -> bool:
    """Only a public name can be a token issuer: never a name inside the copy's network, nor a bare address."""
    return not is_private_name(host) and not is_address(host)


def token_issuer_allowed(issuer: str, listed: list[str]) -> bool:
    """A token issuer: written as https://, on the standard port, with no user, query or fragment, at a public
    name on the list. It is compared exactly with what a token says, so it is checked exactly as written."""
    if not issuer.startswith("https://"):
        return False
    try:
        parts = urlsplit(issuer)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    plain = parts.username is None and port is None and not parts.query and not parts.fragment
    return plain and may_issue_tokens(host) and listed_exactly(host, listed)


def host_allowed(host: str, listed: list[str]) -> bool:
    """host may carry a port, such as test-model:8010."""
    host = without_port(host.strip().lower()).rstrip(".")
    if not host:
        return False
    return is_private_name(host) or listed_exactly(host, listed)


def host_of(address: str) -> str:
    """The host of a web address, or the address itself when it is only a host."""
    return (urlsplit(address).hostname or "") if "://" in address else address


def service_addresses(settings: BaseModel) -> dict[str, str]:
    """Every address a part's settings point at: fields that end in _host, and web addresses ending in _url.

    The public address is where people reach this copy, not a place data is sent to, so it is checked apart.
    """
    found: dict[str, str] = {}
    for name in type(settings).model_fields:
        value = getattr(settings, name)
        if value is None or value == "" or name == "public_url":
            continue
        if name.endswith("_host"):
            found[name.upper()] = str(value)
        elif name.endswith("_url") and isinstance(value, AnyHttpUrl):
            found[name.upper()] = value.host or ""
    return found


def address_problems(region: Region, addresses: dict[str, str]) -> list[str]:
    return [
        f"{setting} points at {host!r}, which is not an address of the {region.name} region."
        " Add it to the region file's service_hosts if it is inside the region."
        for setting, host in addresses.items()
        if not host_allowed(host, region.service_hosts)
    ]


def same_origin(a: AnyHttpUrl, b: AnyHttpUrl) -> bool:
    return (a.scheme, a.host, a.port) == (b.scheme, b.host, b.port)
