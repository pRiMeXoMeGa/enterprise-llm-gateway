"""Step 1 of a call: read the key or token, and find the organization, project, team and person.

- A key reads gw_<region>_...: a key of another region is told so (wrong_region), without being looked up.
- A key is found by its fingerprint in the published settings, so the Gateway never sees a stored key. A key
  that is unknown, revoked or past its end, or whose project, owner or organization stopped, is invalid_key.
- A key may be limited to some addresses. A call from another one is refused after the caller is known, so it
  is recorded (address_not_allowed).
- Anything else is taken for a short-lived token of an approved workload: tokens.py checks it.
Nothing of the key or token is ever logged, traced or put in an error.
"""

import hashlib
import ipaddress
from datetime import UTC, datetime
from uuid import UUID

from llm_gateway.call import Call, Caller
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings
from llm_gateway.tokens import Tokens

KEY_START = "gw_"


def credentials(authorization: str) -> str:
    scheme, _, value = authorization.strip().partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def from_address(client_ip: str, allowed: list[str]) -> bool:
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(n) for n in allowed)


class Identifier:
    def __init__(self, published: PublishedSettings, region: str, tokens: Tokens) -> None:
        self._published, self._region, self._tokens = published, region, tokens

    async def run(self, call: Call) -> None:
        """Sets call.caller and call.identified, or refuses the call."""
        text = credentials(call.authorization)
        if not text:
            raise GatewayError("invalid_key")
        if text.startswith(KEY_START):
            call.caller = self._key(text, call)
        else:
            call.caller = await self._tokens.caller(text, call.asked_project, call.asked_team)
        call.identified = True

    def _key(self, text: str, call: Call) -> Caller:
        region = text[len(KEY_START) :].partition("_")[0]
        if region != self._region:
            raise GatewayError("wrong_region")
        found = self._published.key(hashlib.sha256(text.encode()).hexdigest())
        if found is None:
            raise GatewayError("invalid_key")
        release, key = found
        if datetime.fromisoformat(key["expires_at"]) <= datetime.now(UTC):
            raise GatewayError("invalid_key")
        models = key["model_ids"]
        caller = Caller(
            organization_id=release.organization_id,
            project_id=UUID(key["project_id"]),
            team_id=UUID(key["team_id"]) if key["team_id"] else None,
            user_id=UUID(key["user_id"]) if key["user_id"] else None,
            service_account_id=UUID(key["service_account_id"]) if key["service_account_id"] else None,
            api_key_id=UUID(key["id"]),
            model_ids=frozenset(UUID(m) for m in models) if models else None,
        )
        if key["allowed_ips"] and not from_address(call.client_ip, key["allowed_ips"]):
            call.caller, call.identified = caller, True  # known, so the refused call is recorded
            raise GatewayError("address_not_allowed")
        return caller
