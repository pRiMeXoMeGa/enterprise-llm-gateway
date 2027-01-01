"""Short-lived signed tokens from an application's own cloud, for a workload identity of a service account.

- The token names its issuer, subject and audience. Together they must match a workload identity in the
  published settings, whose audience is always its organization's own, so a token never works elsewhere.
- The issuer must be on the region file's token_issuer_hosts. Its signing keys are fetched from its published
  OpenID address there, at a host on the same list: no prompt or usage is ever sent to it.
- Only the claims are believed after the signature is checked: RS256 or ES256, an end (exp) at most a day after
  the token was made, and a minute of leeway for clocks.
- A service account belongs to one project. Gateway-Project may repeat it; Gateway-Team may name an active team
  of that project, for whose usage the call then counts.
"""

import base64
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from llm_gateway.call import Caller
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings
from llm_shared.region import token_issuer_allowed

ALGORITHMS = ["RS256", "ES256"]
LONGEST_SECONDS = 24 * 3600
LEEWAY_SECONDS = 60
KEYS_KEEP = 3600  # seconds: an issuer's keys are fetched again after this
KEYS_RETRY = 60  # seconds: at most this often when a token names a key not yet known
MOST_BYTES = 1_000_000

Fetch = Callable[[str], Awaitable[Any]]


def _part(text: str, index: int) -> dict[str, Any]:
    """A part of the token, only to find what to check it against: nothing is believed before the signature."""
    piece = text.split(".")[index]
    value = json.loads(base64.urlsafe_b64decode(piece + "=" * (-len(piece) % 4)))
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def web_fetch(client: httpx.AsyncClient) -> Fetch:
    async def fetch(address: str) -> Any:
        answer = await client.get(address)
        answer.raise_for_status()
        if len(answer.content) > MOST_BYTES:
            raise ValueError("too large")
        return answer.json()

    return fetch


class Tokens:
    def __init__(self, published: PublishedSettings, issuer_hosts: list[str], fetch: Fetch) -> None:
        self._published, self._hosts, self._fetch = published, issuer_hosts, fetch
        self._keys: dict[str, tuple[KeySet, float]] = {}

    async def caller(self, text: str, asked_project: str | None, asked_team: str | None) -> Caller:
        try:
            header, claims = _part(text, 0), _part(text, 1)
        except ValueError, IndexError:
            raise GatewayError("invalid_key") from None
        issuer, subject = claims.get("iss"), claims.get("sub")
        audiences = claims.get("aud")
        audiences = [audiences] if isinstance(audiences, str) else audiences
        if not isinstance(issuer, str) or not isinstance(subject, str) or not isinstance(audiences, list):
            raise GatewayError("invalid_key")
        found = next(
            (f for a in audiences if isinstance(a, str) and (f := self._published.workload(issuer, subject, a))), None
        )
        if found is None or not token_issuer_allowed(issuer, self._hosts):
            raise GatewayError("invalid_key")
        release, workload = found
        await self._check(text, str(header.get("kid", "")), issuer, subject, workload["audience"])
        project = UUID(workload["project_id"])
        if asked_project is not None and asked_project.strip().lower() != str(project):
            raise GatewayError(
                "invalid_request", param="Gateway-Project", message="This token belongs to another project."
            )
        team = None
        if asked_team is not None:
            teams = {t["id"] for t in release.snapshot.get("teams", []) if t["project_id"] == str(project)}
            if asked_team.strip().lower() not in teams:
                raise GatewayError(
                    "invalid_request", param="Gateway-Team", message="Name an active team of this token's project."
                )
            team = UUID(asked_team.strip())
        return Caller(release.organization_id, project, team, None, UUID(workload["service_account_id"]), None, None)

    async def _check(self, text: str, key_id: str, issuer: str, subject: str, audience: str) -> None:
        keys = await self._keys_of(issuer, key_id)
        try:
            token = jwt.decode(text, keys, algorithms=ALGORITHMS)
            jwt.JWTClaimsRegistry(
                leeway=LEEWAY_SECONDS,
                iss={"essential": True, "value": issuer},
                sub={"essential": True, "value": subject},
                aud={"essential": True, "value": audience},
                exp={"essential": True},
            ).validate(token.claims)
        except JoseError, ValueError:
            raise GatewayError("invalid_key") from None
        made = token.claims.get("iat", token.claims.get("nbf", time.time()))
        if not isinstance(made, int | float) or token.claims["exp"] - made > LONGEST_SECONDS:
            raise GatewayError("invalid_key")  # not short-lived

    async def _keys_of(self, issuer: str, key_id: str) -> KeySet:
        now = time.monotonic()
        held = self._keys.get(issuer)
        known = held is not None and any(k.kid == key_id for k in held[0].keys)
        if held is None or now - held[1] > KEYS_KEEP or (not known and now - held[1] > KEYS_RETRY):
            try:
                found = await self._fetch(issuer.rstrip("/") + "/.well-known/openid-configuration")
                address = found["jwks_uri"]
                parts = urlsplit(address)
                # The keys must come from a listed issuer host too, never from an address the answer chose.
                if not isinstance(address, str) or not token_issuer_allowed(
                    f"{parts.scheme}://{parts.netloc}", self._hosts
                ):
                    raise ValueError("the keys are not at a listed host")
                held = (KeySet.import_key_set(await self._fetch(address)), now)
                self._keys[issuer] = held
            except httpx.HTTPError, ValueError, KeyError, TypeError, JoseError:
                if held is None:
                    raise GatewayError("invalid_key") from None  # the issuer cannot be reached: nobody is let in
        return held[0]
