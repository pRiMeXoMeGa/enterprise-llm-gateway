"""Microsoft company sign-in: OpenID Connect with the authorization code and PKCE, on the server.

1. start: the browser goes to Microsoft with a random state, a nonce and a PKCE challenge. The state, the nonce
   and the PKCE secret wait in Valkey for 10 minutes, tied to this browser by a cookie of their own.
2. finish: Microsoft sends the browser back with a code. Control swaps the code for an ID token, directly with
   Microsoft, and checks the token completely before believing a word of it:
   - its signature, with Microsoft's published keys, and RS256 only;
   - the issuer, which must be exactly https://login.microsoftonline.com/{tid}/v2.0 for the token's own tenant;
   - the audience, which must be this region's application, and the nonce, which must be the one sent;
   - the times, with one minute of leeway for clocks that differ.
   Whether the tenant is approved by an organization is checked next, in the database (microsoft_accounts.py).

People are known by tenant ID and object ID together, never by email: an address can be renamed or reused.
Only who the person is travels to Microsoft and back. No prompt, answer or usage ever goes there.
"""

import base64
import binascii
import hashlib
import json
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from llm_shared.errors import ApiError

SCOPES = "openid profile email"
KEYS_REFRESH_SECONDS = 24 * 3600
KEYS_RETRY_SECONDS = 60  # an unknown key ID fetches the keys again, at most this often
CLOCK_LEEWAY_SECONDS = 60


class MicrosoftRefused(Exception):
    """The answer from Microsoft cannot be trusted. Its reason is for the logs, never shown to the person."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class MicrosoftPerson:
    """What a checked ID token says."""

    tenant_id: UUID
    object_id: UUID
    email: str | None
    name: str
    roles: frozenset[str]  # app roles from Entra, which role links turn into roles of this product
    second_step: bool  # Microsoft says the person used a second step to sign in (amr contains "mfa")


def code_challenge(verifier: str) -> str:
    """PKCE, method S256: the hash of the secret, so the code is useless to anyone who sees only the address."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def _uuid(value: object, claim: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError:
        raise MicrosoftRefused(f"The {claim} claim is not an ID") from None


class Microsoft:
    """The calls to Microsoft. Every address comes from one setting, which the start check holds to the region."""

    def __init__(self, client_id: UUID, client_secret: str, address: str, redirect_uri: str) -> None:
        base = address.rstrip("/")
        self._base = base
        self._client_id = str(client_id)
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri
        self._authorize = f"{base}/organizations/oauth2/v2.0/authorize"
        self._token = f"{base}/organizations/oauth2/v2.0/token"
        self._keys_address = f"{base}/common/discovery/v2.0/keys"
        self._keys: KeySet | None = None
        self._keys_at = 0.0
        # Never follows a redirect, so nothing can send these calls to another address.
        self._http = httpx.AsyncClient(timeout=10.0, follow_redirects=False)

    async def aclose(self) -> None:
        await self._http.aclose()

    def sign_in_address(self, state: str, nonce: str, verifier: str, *, again: bool = False) -> str:
        """Where the browser goes. again=True asks for the password again, to confirm it is the person."""
        query = {
            "client_id": self._client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "response_mode": "query",
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge(verifier),
            "code_challenge_method": "S256",
            "prompt": "login" if again else "select_account",
        }
        return f"{self._authorize}?{urlencode(query)}"

    async def person(self, code: str, verifier: str, nonce: str) -> MicrosoftPerson:
        """Swaps the code for an ID token and checks it. Raises MicrosoftRefused for anything that is not right."""
        try:
            answer = await self._http.post(
                self._token,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "code_verifier": verifier,
                    "scope": SCOPES,
                },
            )
        except httpx.HTTPError as e:
            raise MicrosoftRefused(f"Microsoft could not be reached ({type(e).__name__})") from None
        if answer.status_code != 200:
            raise MicrosoftRefused(f"Microsoft refused the code (HTTP {answer.status_code})")
        try:
            id_token = answer.json()["id_token"]
        except ValueError, KeyError, TypeError:
            raise MicrosoftRefused("Microsoft's answer has no ID token") from None
        if not isinstance(id_token, str):
            raise MicrosoftRefused("Microsoft's answer has no ID token")
        return await self.check(id_token, nonce)

    async def check(self, id_token: str, nonce: str) -> MicrosoftPerson:
        try:
            header = _header(id_token)
        except ValueError, binascii.Error:
            raise MicrosoftRefused("The ID token cannot be read") from None
        keys = await self._keys_for(str(header.get("kid", "")))
        try:
            token = jwt.decode(id_token, keys, algorithms=["RS256"])
        except JoseError, ValueError:
            raise MicrosoftRefused("The ID token's signature is not right") from None
        claims = token.claims
        tenant_id = _uuid(claims.get("tid"), "tid")
        expected = jwt.JWTClaimsRegistry(
            leeway=CLOCK_LEEWAY_SECONDS,
            iss={"essential": True, "value": f"{self._base}/{tenant_id}/v2.0"},
            aud={"essential": True, "value": self._client_id},
            nonce={"essential": True, "value": nonce},
            exp={"essential": True},
            iat={"essential": True},
            oid={"essential": True},
        )
        try:
            expected.validate(claims)
        except JoseError as e:
            raise MicrosoftRefused(f"The ID token is not for this sign-in ({type(e).__name__})") from None
        return _person(claims, tenant_id)

    async def _keys_for(self, key_id: str) -> KeySet:
        now = time.monotonic()
        known = self._keys is not None and any(k.kid == key_id for k in self._keys.keys)
        stale = now - self._keys_at > KEYS_REFRESH_SECONDS
        if self._keys is None or stale or (not known and now - self._keys_at > KEYS_RETRY_SECONDS):
            try:
                answer = await self._http.get(self._keys_address)
                answer.raise_for_status()
                self._keys = KeySet.import_key_set(answer.json())
                self._keys_at = now
            except (httpx.HTTPError, ValueError, JoseError) as e:
                if self._keys is None:
                    raise MicrosoftRefused(f"Microsoft's keys could not be fetched ({type(e).__name__})") from None
        assert self._keys is not None
        return self._keys


def _header(id_token: str) -> Mapping[str, Any]:
    """Only to pick the key: nothing in it is believed until the signature is checked."""
    head = id_token.split(".", 1)[0]
    value = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))
    if not isinstance(value, dict):
        raise ValueError("not a header")
    return value


def _person(claims: Mapping[str, Any], tenant_id: UUID) -> MicrosoftPerson:
    email = claims.get("email") or claims.get("preferred_username")
    roles = claims.get("roles") or []
    amr = claims.get("amr") or []
    name = claims.get("name")
    return MicrosoftPerson(
        tenant_id=tenant_id,
        object_id=_uuid(claims.get("oid"), "oid"),
        email=email.strip().lower() if isinstance(email, str) and "@" in email else None,
        name=name.strip()[:100] if isinstance(name, str) and name.strip() else "",
        roles=frozenset(r for r in roles if isinstance(r, str)) if isinstance(roles, list) else frozenset(),
        second_step=isinstance(amr, list) and "mfa" in amr,
    )


REFUSED = ApiError(400, "microsoft_refused", "Microsoft sign-in did not work. Try again.")
