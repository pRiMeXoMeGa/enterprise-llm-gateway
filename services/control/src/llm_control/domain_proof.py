"""Proving that an organization owns an email domain, with a DNS record.

The organization publishes a TXT record at _llm-gateway.<domain> whose value only this region can make: a keyed
fingerprint of the organization and the domain. So the value is never stored, and it cannot be guessed or copied
from another organization. The key sits in the region's secret store and is made on first use.

The lookup goes through the copy's own name resolver, like every other name lookup, and sends only the domain.
"""

import base64
import hashlib
import hmac
import re
import secrets
from uuid import UUID

import dns.asyncresolver
import dns.exception
import dns.resolver
from pydantic import SecretStr

from llm_shared.errors import ApiError
from llm_shared.secret_store import SecretStore

KEY_NAME = "domain-proof-key"
RECORD_PREFIX = "_llm-gateway"
VALUE_PREFIX = "llm-gateway-verification="
LOOKUP_SECONDS = 5.0

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")

NOT_A_DOMAIN = ApiError(
    422, "domain_not_valid", "Enter a domain such as example.com, without @ or https://.", param="domain"
)


def normal_domain(text: str) -> str:
    """The domain in the form the database keeps, or NOT_A_DOMAIN. Names in other scripts become their xn-- form."""
    value = text.strip().lower().rstrip(".")
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError:
        raise NOT_A_DOMAIN from None
    labels = value.split(".")
    if len(value) > 253 or len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        raise NOT_A_DOMAIN
    if labels[-1].isdigit():  # an IP address, not a domain
        raise NOT_A_DOMAIN
    return value


def record_name(domain: str) -> str:
    return f"{RECORD_PREFIX}.{domain}"


class DomainProof:
    def __init__(self, store: SecretStore) -> None:
        self._store = store

    def _key(self) -> bytes:
        versions = self._store.versions(KEY_NAME)
        ref = versions[0] if versions else self._store.put(KEY_NAME, SecretStr(secrets.token_urlsafe(32)))
        return self._store.get(ref).get_secret_value().encode()

    def value(self, organization_id: UUID, domain: str) -> str:
        mac = hmac.new(self._key(), f"{organization_id}:{domain}".encode(), hashlib.sha256).digest()
        return VALUE_PREFIX + base64.b32encode(mac[:20]).decode().lower()

    async def proved(self, organization_id: UUID, domain: str) -> bool:
        wanted = self.value(organization_id, domain).encode()
        return any(hmac.compare_digest(found.encode(), wanted) for found in await txt_records(record_name(domain)))


async def txt_records(name: str) -> list[str]:
    """The TXT values at a name. Tests put a stand-in in its place."""
    try:
        answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=LOOKUP_SECONDS)
    except dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.exception.Timeout:
        return []
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]
