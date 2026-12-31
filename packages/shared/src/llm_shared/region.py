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
    # Model servers of our own inside the private network, such as the built-in test model. A provider account marked
    # as our own server may point only at these, so no customer can point the product at its database or other
    # internal services. A name here matches with any port.
    own_server_hosts: list[Host] = []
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


# Where a provider account may point ---------------------------------------------------------------------------
#
# A provider account is a form field where a person types an address, and the product then calls it with a secret.
# So an internal system must never be reachable through it (server-side request forgery). Only our own servers may
# be on the private network, and nothing may ever reach the cloud machine's own key service.

# The cloud machines' own key services, which hand out the machine's credentials. Never, for any account.
_NEVER = [
    ipaddress.ip_network("169.254.0.0/16"),  # link-local, with AWS, Azure and Google at 169.254.169.254
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fd00:ec2::254/128"),  # AWS over IPv6
    ipaddress.ip_network("100.100.100.200/32"),  # Alibaba Cloud
]
_NEVER_NAMES = {"metadata", "metadata.google.internal", "instance-data", "instance-data.ec2.internal"}
_ADDRESS = re.compile(r"^(?:\[(?P<v6>[0-9A-Fa-f:.]+)\]|(?P<name>[^\s/@:\[\]?#]+))(?::(?P<port>\d{1,5}))?$")


# What the system would read as an IPv4 address: up to four parts, each a decimal, octal or hexadecimal number.
_NUMBERS = re.compile(r"^(0x[0-9a-f]*|[0-9]+)(\.(0x[0-9a-f]*|[0-9]+)){0,3}$", re.IGNORECASE)


def _looks_like_number(text: str) -> bool:
    return _NUMBERS.fullmatch(text) is not None


def _ip(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        found = ipaddress.ip_address(text)
    except ValueError:
        return _as_ipv4(text) if _looks_like_number(text) else None
    if isinstance(found, ipaddress.IPv6Address) and found.ipv4_mapped is not None:
        return found.ipv4_mapped
    return found


def _never(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        any(ip in net for net in _NEVER)
        or ip.is_multicast
        or ip.is_unspecified
        or (ip.is_reserved and not ip.is_loopback)  # Python counts ::1 as reserved, being inside ::/8
        or (isinstance(ip, ipaddress.IPv4Address) and ip == ipaddress.IPv4Address("255.255.255.255"))
    )


def _private_network_name(name: str) -> bool:
    """A name that only works inside a private network."""
    return is_private_name(name) or name.endswith((".internal", ".local", ".localhost", ".lan", ".home.arpa"))


def provider_address_refusal(address: str, *, own_server: bool) -> str | None:
    """Why this host (with an optional port) can never be a provider account's address, or None.

    A public name is never refused here: whether the region allows it is a separate question, and an account at a
    public name outside the region is saved but switched off.
    """
    found = _ADDRESS.fullmatch(address.strip())
    if found is None or (found["port"] and not 0 < int(found["port"]) < 65536):
        return "Write only the server's name, with a port if it needs one, such as api.example.com:443."
    host = (found["v6"] or found["name"]).lower().rstrip(".")
    if len(host) > 253 or any(len(label) > 63 for label in host.split(".")):
        return "This name is too long to be a server's name."
    ip = _ip(host)
    if ip is None and _looks_like_number(host):
        return "This is not a valid address."
    if (ip is not None and _never(ip)) or host in _NEVER_NAMES:
        return "This address belongs to the cloud machine itself, not to a provider."
    if ip is not None and not own_server:
        return "Use the provider's name, not a number: a number hides where the calls go."
    if ip is not None and str(ip) != host and not found["v6"]:
        return "Write the address in full, such as 10.0.0.5."
    if not own_server and (_private_network_name(host) or (ip is not None and not ip.is_global)):
        return "This address is inside a private network. Only an account marked as our own server may use one."
    return None


def split_address(address: str) -> tuple[str, int | None]:
    """The host and port of an address that provider_address_refusal accepted, such as ("ollama", 11434)."""
    found = _ADDRESS.fullmatch(address.strip())
    if found is None:
        raise ValueError("Not an address.")
    return (found["v6"] or found["name"]).lower().rstrip("."), int(found["port"]) if found["port"] else None


def provider_allowed_here(address: str, region: Region, *, own_server: bool) -> bool:
    """Whether calls may go to this address in this region: a provider address the region file lists, or, for an
    account marked as our own server, one of the region's own servers. Assumes provider_address_refusal found
    nothing."""
    host = without_port(address.strip().lower()).rstrip(".")
    if own_server and listed_exactly(host, region.own_server_hosts):
        return True
    return _ip(host) is None and listed_exactly(host, region.provider_hosts)


def looked_up_address_refusal(ip_text: str, *, own_server: bool) -> str | None:
    """Why a call may not go to an address a name led to, or None. Checked just before every call, on the address
    the call then goes to, so a name cannot lead to an internal system after it was checked."""
    ip = _ip(ip_text)
    if ip is None:
        return "The name led to something that is not an address."
    if _never(ip):
        return "The name leads to the cloud machine itself, not to a provider."
    if not own_server and not ip.is_global:
        return "The name leads into a private network. Only an account marked as our own server may go there."
    return None
