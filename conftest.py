"""Fixtures for tests that need a real PostgreSQL 18, Valkey 9 and the local mailbox.

See CONTRIBUTING.md for how to start them.

Without the TEST_* settings these tests are skipped, unless REQUIRE_SERVICES=1, as in GitHub Actions:
there a missing service is a failure, so a skip can never hide a problem.
"""

import base64
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from llm_shared.published_settings import new_key_pair

if TYPE_CHECKING:
    from llm_shared.secret_store import LocalSecretStore

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Services:
    postgres_host: str
    postgres_port: int
    owner: str
    owner_password: str = field(repr=False)
    valkey_host: str
    valkey_port: int
    valkey_password: str = field(repr=False)
    mailpit_host: str
    mailpit_smtp_port: int
    mailpit_http_port: int

    def connect(
        self, database: str = "postgres", user: str | None = None, password: str | None = None
    ) -> psycopg.Connection:
        return psycopg.connect(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=database,
            user=user or self.owner,
            password=password or self.owner_password,
            autocommit=True,
        )


@pytest.fixture(scope="session")
def services() -> Services:
    names = [
        "TEST_POSTGRES_HOST",
        "TEST_POSTGRES_PORT",
        "TEST_POSTGRES_USER",
        "TEST_POSTGRES_PASSWORD",
        "TEST_VALKEY_HOST",
        "TEST_VALKEY_PORT",
        "TEST_VALKEY_PASSWORD",
        "TEST_MAILPIT_HOST",
        "TEST_MAILPIT_SMTP_PORT",
        "TEST_MAILPIT_HTTP_PORT",
    ]
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        if os.environ.get("REQUIRE_SERVICES") == "1":
            pytest.fail(
                f"These tests need PostgreSQL, Valkey and the local mailbox, but {', '.join(missing)} is not set."
            )
        pytest.skip("PostgreSQL and Valkey are not set up for tests. See CONTRIBUTING.md.")
    e = os.environ
    return Services(
        e["TEST_POSTGRES_HOST"],
        int(e["TEST_POSTGRES_PORT"]),
        e["TEST_POSTGRES_USER"],
        e["TEST_POSTGRES_PASSWORD"],
        e["TEST_VALKEY_HOST"],
        int(e["TEST_VALKEY_PORT"]),
        e["TEST_VALKEY_PASSWORD"],
        e["TEST_MAILPIT_HOST"],
        int(e["TEST_MAILPIT_SMTP_PORT"]),
        int(e["TEST_MAILPIT_HTTP_PORT"]),
    )


@pytest.fixture
def fresh_database(services: Services) -> Iterator[str]:
    """A new, empty database for one test. It is removed afterwards."""
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name
    finally:
        with services.connect() as c:
            c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def write_secret(folder: Path, name: str, value: str) -> str:
    path = folder / name
    path.write_text(value, encoding="utf-8")
    return str(path)


def migrated(services: Services, database: str, folder: Path) -> Path:
    """Brings a fresh database up to date with made-up passwords for every login. Returns their folder."""
    from llm_control.init_secrets import LOGINS
    from llm_control.migrate import migrate

    folder.mkdir(exist_ok=True)
    for i, login in enumerate(LOGINS):
        (folder / login).write_text(f"made-up-test-password-{i}", encoding="utf-8")
    migrate(
        host=services.postgres_host,
        port=services.postgres_port,
        database=database,
        owner=services.owner,
        owner_password=services.owner_password,
        migrations=ROOT / "database" / "migrations",
        logins=folder,
    )
    return folder


def login_env(services: Services, database: str) -> dict[str, str]:
    return {
        "DATABASE_HOST": services.postgres_host,
        "DATABASE_PORT": str(services.postgres_port),
        "DATABASE_NAME": database,
    }


def control_env(folder: Path, **extra: str) -> dict[str, str]:
    """Settings for Control in a test: made-up secrets, and the UAE file with a made-up mail server and token issuer."""
    import base64

    from llm_shared.region import REGIONS_DIR
    from llm_shared.secret_store import new_key

    folder.mkdir(exist_ok=True)
    region = folder / "uae.toml"
    uae = (REGIONS_DIR / "uae.toml").read_text(encoding="utf-8")
    uae = uae.replace("service_hosts = []", 'service_hosts = ["mail.example.com"]')
    uae = uae.replace(
        'own_server_hosts = ["test-model"]', 'own_server_hosts = ["test-model", "127.0.0.1", "localhost"]'
    )
    region.write_text(
        uae.replace("token_issuer_hosts = []", 'token_issuer_hosts = ["sts.example.com"]'), encoding="utf-8"
    )
    return {
        "VALKEY_PASSWORD_FILE": write_secret(folder, "valkey_password", "made-up-x"),
        "DATABASE_PASSWORD_FILE": write_secret(folder, "app_control", "made-up-y"),
        "PLATFORM_DATABASE_PASSWORD_FILE": write_secret(folder, "app_platform", "made-up-z"),
        "SIGN_IN_DATABASE_PASSWORD_FILE": write_secret(folder, "app_sign_in", "made-up-s"),
        "SESSION_KEY_FILE": write_secret(folder, "session_key", "made-up-session-key-" + "0123456789abcdef"),
        "SETTINGS_SIGNING_KEY_FILE": write_secret(folder, "settings_signing_key", SIGNING_KEY.get_secret_value()),
        # For the Gateway, when a test starts it with these settings.
        "SETTINGS_PUBLIC_KEY_FILE": write_secret(folder, "settings_public_key", SIGNING_PUBLIC_KEY),
        "SECRET_STORE_KEY_FILE": write_secret(folder, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(folder / "secrets.json"),
        "REGION_FILE": str(region),
        "PUBLIC_URL": "https://uae.example.com",
        **extra,
    }


# The signing key of published settings in every test, so a test can check versions with its public half.
SIGNING_KEY, SIGNING_PUBLIC_KEY = new_key_pair()


# People who sign in to Control ---------------------------------------------------------------------------------------
# Each test gets its own made-up addresses and its own IP address, so the limits of one test never touch another.

GOOD = "quiet-mountain-lakes-at-dawn"
NEW = "seven-green-kites-over-the-bay"

type Client = Callable[..., TestClient]


@pytest.fixture(scope="module")
def database(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    with new_test_database(services, tmp_path_factory) as made:
        yield made


@contextmanager
def new_test_database(services: Services, tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    """An empty, up-to-date database. Afterwards it is dropped, and its published settings leave the shared Valkey."""
    name = "test_" + secrets.token_hex(6)
    with services.connect() as c:
        c.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    try:
        yield name, migrated(services, name, tmp_path_factory.mktemp("logins"))
    finally:
        try:
            forget_published(services, name)
        finally:
            with services.connect() as c:
                c.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def forget_published(services: Services, name: str) -> None:
    """Takes the published settings of a test database's organizations out of the shared Valkey, and no others."""
    from redis import Redis

    from llm_shared.published_settings import INDEX, release_key

    with services.connect(name) as c:
        if c.execute("select to_regclass('tenancy.organizations')").fetchone() == (None,):
            return  # its migration failed before the tables were made
        orgs = [row[0] for row in c.execute("select id from tenancy.organizations").fetchall()]
    if not orgs:
        return
    r = Redis(host=services.valkey_host, port=services.valkey_port, password=services.valkey_password)
    try:
        r.hdel(INDEX, *(str(org) for org in orgs))
        r.delete(*(release_key(org) for org in orgs))
    finally:
        r.close()


@pytest.fixture
def control(services: Services, database: tuple[str, Path], tmp_path: Path) -> Iterator[Client]:
    """Starts Control with the given settings. Answers come at once unless a test asks for the delay.

    Every client sends the website's own address as its Origin, as a browser on the website does.
    """
    import base64

    from llm_control.app import create_app
    from llm_control.settings import ControlSettings
    from llm_shared.secret_store import new_key
    from llm_shared.settings import load

    name, logins = database
    opened: list[TestClient] = []
    # One secret store for every client of a test, as a region has one: an app added on one device works on another.
    vault = {
        "SECRET_STORE_KEY_FILE": write_secret(tmp_path, "vault_key", base64.urlsafe_b64encode(new_key()).decode()),
        "SECRET_STORE_PATH": str(tmp_path / "secrets.json"),
    }

    def start(**settings: str) -> TestClient:
        env = control_env(
            tmp_path / f"control-{len(opened)}",
            **login_env(services, name),
            **vault,
            DATABASE_PASSWORD_FILE=str(logins / "app_control"),
            PLATFORM_DATABASE_PASSWORD_FILE=str(logins / "app_platform"),
            SIGN_IN_DATABASE_PASSWORD_FILE=str(logins / "app_sign_in"),
            VALKEY_HOST=services.valkey_host,
            VALKEY_PORT=str(services.valkey_port),
            VALKEY_USER="default",  # the test Valkey has one user; test_valkey_users.py tries each part's own
            VALKEY_PASSWORD_FILE=write_secret(tmp_path, "valkey", services.valkey_password),
            LOCAL_MAILBOX_HOST=services.mailpit_host,
            LOCAL_MAILBOX_PORT=str(services.mailpit_smtp_port),
            **{"TRUST_PROXY": "true", "PUBLIC_ANSWER_SECONDS": "0", **settings},
        )
        client = TestClient(create_app(load(ControlSettings, env)), base_url="https://testserver")
        # A made-up address of its own, from the range kept for examples, so no two clients ever share one.
        # It is written the short way, as the database gives it back.
        made_up = "2001:db8::" + ":".join(secrets.token_hex(2) for _ in range(3))
        client.headers["x-real-ip"] = str(ipaddress.IPv6Address(made_up))
        client.headers["origin"] = env["PUBLIC_URL"]
        opened.append(client.__enter__())
        return client

    yield start
    for client in opened:
        client.__exit__(None, None, None)


def address() -> str:
    return f"made-up-{uuid.uuid4().hex[:12]}@northwind.example"


def mails(services: Services, to: str, wait: float = 5.0) -> list[str]:
    """The texts of every mail sent to one address, oldest first."""
    base = f"http://{services.mailpit_host}:{services.mailpit_http_port}/api/v1"  # the local test mailbox
    deadline = time.monotonic() + wait
    while True:
        query = urllib.parse.quote(f'to:"{to}"')
        with urllib.request.urlopen(f"{base}/search?query={query}", timeout=5) as r:  # noqa: S310  (http only)
            found = json.load(r)["messages"]
        if found or time.monotonic() > deadline:
            break
        time.sleep(0.1)
    texts = []
    for m in reversed(found):
        with urllib.request.urlopen(f"{base}/message/{m['ID']}", timeout=5) as r:  # noqa: S310  (http only)
            texts.append(json.load(r)["Text"])
    return texts


def token(text: str) -> str:
    found = re.search(r"#token=([A-Za-z0-9_-]+)", text)
    assert found is not None, text
    return found.group(1)


def sign_up(client: TestClient, email: str, password: str = GOOD) -> None:
    r = client.post("/api/v1/auth/sign-up", json={"email": email, "password": password, "display_name": "Made-up"})
    assert r.status_code == 202, r.text


def confirmed(client: TestClient, services: Services, email: str, password: str = GOOD) -> None:
    sign_up(client, email, password)
    r = client.post("/api/v1/auth/verify-email", json={"token": token(mails(services, email)[-1])})
    assert r.status_code == 204, r.text


def sign_in(client: TestClient, email: str, password: str = GOOD) -> Any:
    return client.post("/api/v1/auth/sign-in", json={"email": email, "password": password})


def owner_row(services: Services, database: tuple[str, Path], query: str, params: list[Any]) -> tuple[Any, ...]:
    with services.connect(database[0]) as c:
        found = c.execute(query.encode(), params).fetchone()
    assert found is not None
    return tuple(found)


def at_once(count: int, call: Callable[[], Any]) -> list[Any]:
    """Sends count requests at the same moment, the way an attacker's script would."""
    start = threading.Barrier(count)

    def one() -> Any:
        start.wait()
        return call()

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(lambda _: one(), range(count)))


# The second step ----------------------------------------------------------------------------------------------------


def app_secret(setup_address: str) -> bytes:
    """The secret an authenticator app reads from the setup address."""
    import base64

    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(setup_address).query))
    return base64.b32decode(query["secret"] + "=" * (-len(query["secret"]) % 8))


def app_code(secret: bytes, offset: int = 0) -> str:
    """The code the app shows now, or offset steps of 30 seconds later. One step later is still accepted."""
    from llm_control.app_codes import code, step_at

    return code(secret, step_at(time.time()) + offset)


def with_app(client: TestClient) -> tuple[bytes, list[str]]:
    """Adds an authenticator app for the signed-in person and switches it on. Returns its secret and recovery codes.

    It uses the code for now, so app_code(secret, 1) still works once more. Tests that need more codes than that
    use a recovery code.
    """
    r = client.post("/api/v1/me/second-factors", json={"kind": "authenticator", "label": "Phone"})
    assert r.status_code == 201, r.text
    secret = app_secret(r.json()["setup_address"])
    r2 = client.post(f"/api/v1/me/second-factors/{r.json()['id']}/confirm", json={"code": app_code(secret)})
    assert r2.status_code == 204, r2.text
    return secret, r.json()["recovery_codes"]


def api_routes(app: Any) -> list[Any]:
    """Every APIRoute of an app, also those inside included routers."""
    from llm_control.operations import api_routes as found

    return found(app)


# A stand-in for Microsoft sign-in -------------------------------------------------------------------------------------
# A small web server that the tests start. It signs real tokens with a key of its own, and can be told to send a
# broken one. No real tenant or account is needed.

MADE_UP_CLIENT_ID = "11111111-2222-3333-4444-555555555555"
MADE_UP_CLIENT_SECRET = "made-up-client-secret"  # noqa: S105  (a stand-in's, never real)


@dataclass
class Person:
    tenant_id: str
    object_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    email: str = field(default_factory=lambda: address())
    name: str = "Made-up Person"
    roles: list[str] = field(default_factory=list)
    amr: list[str] = field(default_factory=lambda: ["pwd"])


class MicrosoftStandIn:
    """Plays login.microsoftonline.com: the token address and the signing keys, and the browser's visit there."""

    def __init__(self) -> None:
        from fastapi import FastAPI, Request
        from joserfc.jwk import RSAKey

        self._rsa = RSAKey
        self.generation = 0
        self.rotate()
        self.codes: dict[str, dict[str, Any]] = {}
        app = FastAPI()

        @app.get("/common/discovery/v2.0/keys")
        def keys() -> dict[str, Any]:
            return {"keys": [self.key.as_dict(private=False)]}

        @app.post("/organizations/oauth2/v2.0/token")
        async def token_endpoint(request: Request) -> Any:
            import base64
            import hashlib

            from fastapi.responses import JSONResponse

            form = {k: v[0] for k, v in urllib.parse.parse_qs((await request.body()).decode()).items()}
            code, code_verifier = form.get("code", ""), form.get("code_verifier", "")
            client_id, client_secret = form.get("client_id"), form.get("client_secret")
            redirect_uri, grant_type = form.get("redirect_uri"), form.get("grant_type")
            found = self.codes.pop(code, None)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).decode().rstrip("=")
            if (
                found is None
                or found["refuse_code"]
                or grant_type != "authorization_code"
                or client_id != MADE_UP_CLIENT_ID
                or client_secret != MADE_UP_CLIENT_SECRET
                or redirect_uri != found["redirect_uri"]
                or challenge != found["code_challenge"]
            ):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return {"token_type": "Bearer", "id_token": self.id_token(found), "access_token": "made-up"}

        self.app = app
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"

    def rotate(self) -> None:
        """A new signing key with a new ID, as Microsoft changes its keys from time to time."""
        self.generation += 1
        kid = f"stand-in-{self.generation}"
        self.key = self._rsa.generate_key(2048, parameters={"kid": kid, "alg": "RS256", "use": "sig"})
        # Another key with the same ID: a token signed with it must be refused.
        self.other_key = self._rsa.generate_key(2048, parameters={"kid": kid, "alg": "RS256", "use": "sig"})

    def id_token(self, found: dict[str, Any]) -> str:
        from joserfc import jwt

        person: Person = found["person"]
        now = int(time.time())
        claims = {
            "iss": f"{self.base}/{person.tenant_id}/v2.0",
            "aud": MADE_UP_CLIENT_ID,
            "tid": person.tenant_id,
            "oid": person.object_id,
            "sub": "made-up-subject",
            "name": person.name,
            "preferred_username": person.email,
            "email": person.email,
            "roles": person.roles,
            "amr": person.amr,
            "nonce": found["nonce"],
            "iat": now,
            "nbf": now,
            "exp": now + 3600,
            **found["changes"],
        }
        key = self.other_key if found["wrong_key"] else self.key
        signed = jwt.encode({"alg": "RS256", "kid": self.key.kid}, claims, key)
        if found["tampered"]:  # one character of the claims changed after signing
            head, body, signature = signed.split(".")
            body = body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1]
            signed = f"{head}.{body}.{signature}"
        return signed

    def visit(
        self,
        start: str,
        person: Person,
        *,
        changes: dict[str, Any] | None = None,
        wrong_key: bool = False,
        refuse_code: bool = False,
        tampered: bool = False,
    ) -> str:
        """What the browser does at Microsoft: the person signs in, and Microsoft sends them back with a code."""
        url = urllib.parse.urlsplit(start)
        assert f"{url.scheme}://{url.netloc}" == self.base and url.path == "/organizations/oauth2/v2.0/authorize", start
        q = dict(urllib.parse.parse_qsl(url.query))
        assert q["client_id"] == MADE_UP_CLIENT_ID and q["response_type"] == "code"
        assert q["code_challenge_method"] == "S256" and "openid" in q["scope"].split()
        code = secrets.token_urlsafe(16)
        self.codes[code] = {
            "person": person,
            "nonce": q["nonce"],
            "redirect_uri": q["redirect_uri"],
            "code_challenge": q["code_challenge"],
            "changes": changes or {},
            "wrong_key": wrong_key,
            "refuse_code": refuse_code,
            "tampered": tampered,
        }
        return f"{q['redirect_uri']}?{urllib.parse.urlencode({'code': code, 'state': q['state']})}"


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture(scope="session")
def microsoft() -> Iterator[MicrosoftStandIn]:
    import uvicorn

    stand_in = MicrosoftStandIn()
    # log_config=None: the stand-in leaves the logging of the tests as it is.
    config = uvicorn.Config(stand_in.app, host="127.0.0.1", port=stand_in.port, log_config=None, access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the stand-in for Microsoft did not start"
    yield stand_in
    server.should_exit = True
    thread.join(5)


def microsoft_settings(stand_in: MicrosoftStandIn, folder: Path) -> dict[str, str]:
    folder.mkdir(exist_ok=True)
    return {
        "MICROSOFT_CLIENT_ID": MADE_UP_CLIENT_ID,
        "MICROSOFT_CLIENT_SECRET_FILE": write_secret(folder, "microsoft_secret", MADE_UP_CLIENT_SECRET),
        "MICROSOFT_SIGN_IN_ADDRESS": stand_in.base,
    }


# A provider for the connection test -------------------------------------------------------------------------------


def made_up_tls(folder: Path) -> tuple[Path, Path, Path]:
    """A made-up authority and a certificate it signed for 127.0.0.1 and localhost: (authority, certificate, key)."""
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = dt.datetime.now(dt.UTC)

    def name(text: str) -> x509.Name:
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])

    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = (
        x509.CertificateBuilder()
        .subject_name(name("Made-up test authority"))
        .issuer_name(name("Made-up test authority"))
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(name("localhost"))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    paths = folder / "authority.pem", folder / "server.pem", folder / "server-key.pem"
    paths[0].write_bytes(ca.public_bytes(pem))
    paths[1].write_bytes(leaf.public_bytes(pem))
    paths[2].write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return paths


class OpenAIStandIn:
    """Plays an OpenAI-style server over TLS: it lists models for a key it knows, and refuses any other.
    It remembers what each call sent as its key, so a test can see where a secret went."""

    def __init__(self) -> None:
        from fastapi import FastAPI, Header, HTTPException

        self.keys: set[str] = set()
        self.calls = 0
        self.sent: list[str] = []
        app = FastAPI()

        @app.get("/v1/models")
        def models(authorization: str = Header("")) -> dict[str, Any]:
            self.calls += 1
            self.sent.append(authorization.removeprefix("Bearer "))
            if authorization.removeprefix("Bearer ") not in self.keys:
                raise HTTPException(401, "Incorrect API key provided.")
            return {"object": "list", "data": [{"id": "made-up-chat", "object": "model"}]}

        self.app = app
        self.port = _free_port()
        self.host = f"127.0.0.1:{self.port}"
        self.trust: Any = None  # the ssl context that trusts its made-up authority, once it runs

    def answers(self, key: str) -> int:
        """What a running call does: it sends the key and gets the model list."""
        r = httpx.get(f"https://{self.host}/v1/models", headers={"authorization": f"Bearer {key}"}, verify=self.trust)
        return r.status_code


@pytest.fixture(scope="session")
def openai(tmp_path_factory: pytest.TempPathFactory) -> Iterator[OpenAIStandIn]:
    """The stand-in, and Control set to trust its made-up authority as well as the usual ones."""
    import functools
    import ssl

    import uvicorn

    import llm_control.app
    from llm_control.connection import ProviderCalls

    authority, certificate, key = made_up_tls(tmp_path_factory.mktemp("tls"))
    stand_in = OpenAIStandIn()
    stand_in.trust = ssl.create_default_context()
    stand_in.trust.load_verify_locations(authority)
    server = uvicorn.Server(
        uvicorn.Config(
            stand_in.app,
            host="127.0.0.1",
            port=stand_in.port,
            log_config=None,
            access_log=False,
            ssl_certfile=str(certificate),
            ssl_keyfile=str(key),
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the stand-in for OpenAI did not start"
    trusting = functools.partial(ProviderCalls, verify=stand_in.trust)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(llm_control.app, "ProviderCalls", trusting)
        yield stand_in
    server.should_exit = True
    thread.join(5)


class TestModelServer:
    """The built-in test model, running for real on this computer, as a server of our own without a key."""

    __test__ = False  # not a test class, despite its name

    def __init__(self, port: int) -> None:
        self.port = port
        self.host = f"127.0.0.1:{port}"


@pytest.fixture(scope="session")
def test_model() -> Iterator[TestModelServer]:
    import uvicorn

    from llm_test_model.app import create_app
    from llm_test_model.settings import TestModelSettings

    server_of = TestModelServer(_free_port())
    app = create_app(TestModelSettings(slow_seconds=0))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=server_of.port, log_config=None, access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the test model did not start"
    yield server_of
    server.should_exit = True
    thread.join(5)


def trial_region(services: Services, database: tuple[str, Path]) -> None:
    """Makes the copy a trial, as a first start with the test model does, with the place "this computer"."""
    from llm_shared.region import TRIAL_LOCATION

    with services.connect(database[0]) as c:
        c.execute(
            "insert into ops.region (code, web_address, time_zone, currency, is_trial)"
            " values ('uae', 'https://uae.example.com', 'Asia/Dubai', 'AED', true) on conflict do nothing"
        )
        c.execute("update ops.region set is_trial = true")
        c.execute(
            "insert into ops.approved_locations (code, description, checked_at, source_url, trial_only)"
            " values (%s, 'This computer, for trying the product only', now(), 'docs/architecture/regions.md', true)"
            " on conflict do nothing",
            [TRIAL_LOCATION],
        )


def vault(tmp_path: Path, *, writable: bool = False) -> LocalSecretStore:
    """The same secret store Control uses in this test, as the Gateway reads it: read only, unless asked."""
    from llm_shared.secret_store import LocalSecretStore

    key = base64.urlsafe_b64decode((tmp_path / "vault_key").read_text(encoding="utf-8").strip())
    return LocalSecretStore(tmp_path / "secrets.json", key, writable=writable)


# Organizations, until step 1.09 can make them ------------------------------------------------------------------------


def organization(services: Services, database: tuple[str, Path], **columns: Any) -> uuid.UUID:
    """A made-up organization, written straight into the database."""
    org = uuid.uuid4()
    values = {"id": org, "name": "Northwind", "slug": f"northwind-{org.hex[:10]}", **columns}
    query = sql.SQL("insert into tenancy.organizations ({}) values ({})").format(
        sql.SQL(", ").join(map(sql.Identifier, values)), sql.SQL(", ").join(sql.Placeholder() * len(values))
    )
    with services.connect(database[0]) as c:
        c.execute(query, list(values.values()))
    return org


def member(services: Services, database: tuple[str, Path], org: uuid.UUID, email: str, *roles: str) -> None:
    """Makes the person with this sign-in address a member of the organization, with the given roles."""
    with services.connect(database[0]) as c:
        person = c.execute("select user_id from identity.password_logins where login_email = %s", [email]).fetchone()
        assert person is not None, email
        c.execute(
            "insert into tenancy.organization_members (organization_id, user_id) values (%s, %s)", [org, person[0]]
        )
        for role in roles:
            c.execute(
                "insert into tenancy.role_assignments (organization_id, user_id, role_code, granted_by)"
                " values (%s, %s, %s, %s)",
                [org, person[0], role, person[0]],  # given by a person, so Microsoft never takes it away
            )


def new_org(services: Services, database: tuple[str, Path]) -> uuid.UUID:
    return organization(services, database, require_second_factor=False)


def signed_in_member(
    control: Client, services: Services, database: tuple[str, Path], org: uuid.UUID, *roles: str
) -> tuple[TestClient, str]:
    """A signed-in member with these roles, and an app, so changes that ask for a recent code work at once."""
    client = control()
    email = address()
    confirmed(client, services, email)
    member(services, database, org, email, *roles)
    assert sign_in(client, email).json() == {"status": "signed_in"}
    with_app(client)
    return client, email


def user_id_of(services: Services, database: tuple[str, Path], email: str) -> str:
    (found,) = owner_row(
        services, database, "select user_id from identity.password_logins where login_email = %s", [email]
    )
    return str(found)


def fill(value: Any, names: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: names[m.group(1)], value)
    if isinstance(value, dict):
        return {k: fill(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, names) for v in value]
    return value


def platform_owner(control: Client, services: Services, database: tuple[str, Path]) -> TestClient:
    """A signed-in platform owner with an app, in a region whose first setup is finished."""
    client = control()
    email = address()
    confirmed(client, services, email)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into identity.platform_owners (user_id)"
            " select user_id from identity.password_logins where login_email = %s",
            [email],
        )
        # The emergency account that a finished setup has.
        if not c.execute("select from identity.platform_owners where is_emergency_account").fetchone():
            (helper,) = c.execute(
                "insert into identity.users (display_name, contact_email, status)"
                " values ('Omar', 'made-up-helper@northwind.example', 'active') returning id"
            ).fetchone() or (None,)
            c.execute(
                "insert into identity.platform_owners (user_id, is_emergency_account) values (%s, true)", [helper]
            )
    assert sign_in(client, email).json() == {"status": "signed_in"}
    with_app(client)
    return client


def project_member(
    control: Client, services: Services, database: tuple[str, Path], org: uuid.UUID, role: str, project: str
) -> tuple[TestClient, str]:
    """A signed-in member whose only role is a project role, for this one project."""
    client = control()
    email = address()
    confirmed(client, services, email)
    member(services, database, org, email)
    with services.connect(database[0]) as c:
        c.execute(
            "insert into tenancy.role_assignments (organization_id, user_id, role_code, project_id, granted_by)"
            " select %s, user_id, %s, %s, user_id from identity.password_logins where login_email = %s",
            [org, role, project, email],
        )
    assert sign_in(client, email).json() == {"status": "signed_in"}
    with_app(client)
    return client, email


def new_project(admin: TestClient, org: uuid.UUID, owner: str, **fields: Any) -> dict[str, Any]:
    r = admin.post(
        f"/api/v1/organizations/{org}/projects",
        json={"name": "Made-up " + uuid.uuid4().hex[:8], "owner_id": owner, **fields},
    )
    assert r.status_code == 201, r.text
    found: dict[str, Any] = r.json()
    return found


# A customer with models, for the tests of steps 1.15 and 1.16 ------------------------------------------------------

ORG = "/api/v1/organizations/{}"
REGION = "/api/v1/region"
TRIAL = "this-computer"


class Lab:
    """A customer with an account at the running test model, its admin, a finance admin and the platform owner."""

    def __init__(
        self, control: Client, services: Services, database: tuple[str, Path], test_model: TestModelServer
    ) -> None:
        trial_region(services, database)
        self.services, self.database, self.server = services, database, test_model
        self.owner = platform_owner(control, services, database)
        self.id = new_org(services, database)
        self.admin, email = signed_in_member(control, services, database, self.id, "organization_admin")
        self.admin_email = email
        self.admin_id = user_id_of(services, database, email)
        self.finance, _ = signed_in_member(control, services, database, self.id, "finance_admin")
        self.path = ORG.format(self.id)
        self.allowed: list[str] = []
        self.control = control

    def model(self, name: str) -> dict[str, Any]:
        found: list[dict[str, Any]] = self.admin.get("/api/v1/models", params={"search": name}).json()["items"]
        return next(m for m in found if m["name"] == name)

    def allow(self, *names: str) -> None:
        self.allowed += [self.model(n)["id"] for n in names]
        r = self.owner.put(REGION + f"/organizations/{self.id}/models", json=self.allowed)
        assert r.status_code == 204, r.text

    def provider(self, code: str) -> str:
        found = self.admin.get(self.path + "/providers", params={"limit": 100}).json()["items"]
        return str(next(p["id"] for p in found if p["code"] == code))

    def account(self, **fields: Any) -> dict[str, Any]:
        sub = self.admin.post(
            self.path + "/subscriptions",
            json={"provider_id": self.provider("test-model"), "name": "Test " + uuid.uuid4().hex[:6]},
        ).json()
        r = self.admin.post(
            self.path + "/accounts",
            json={
                "subscription_id": sub["id"],
                "name": "Test model",
                "connection_type": "test_model",
                "sign_in_method": "private_network",
                "is_self_hosted": True,
                "plain_http": True,
                "endpoint_host": self.server.host,
                "base_path": "/v1",
                "owner_id": self.admin_id,
                **fields,
            },
        )
        assert r.status_code == 201, r.text
        return dict(r.json())

    def deploy(self, account: dict[str, Any], name: str = "test-chat", **fields: Any) -> Any:
        model = self.model(fields.pop("model", name))
        body = {
            "account_id": account["id"],
            "model_id": model["id"],
            "provider_model_name": name,
            "accepts_formats": ["embeddings"] if model["kind"] == "embedding" else ["chat_completions"],
            "processing_location": TRIAL,
            **fields,
        }
        return self.admin.post(self.path + "/deployments", json=body)

    def price(self, name: str, *, approve: bool = True, **fields: Any) -> dict[str, Any]:
        body = {
            "model_id": self.model(name)["id"],
            "valid_during": {},
            "basis": "internal_rate",
            "source": "Our rate for the test model",
            "lines": [
                {"unit": "input_token", "usd_per_million": "0.10"},
                {"unit": "cached_input_token", "usd_per_million": "0.01"},
                {"unit": "output_token", "usd_per_million": "0.40"},
            ],
            **fields,
        }
        made = self.finance.post(self.path + "/prices", json=body)
        assert made.status_code == 201, made.text
        if not approve:
            return dict(made.json())
        done = self.owner.post(self.path + f"/prices/{made.json()['id']}/approve")
        assert done.status_code == 200, done.text
        return dict(done.json())

    def add_to_catalog(self, name: str, kind: str = "chat") -> dict[str, Any]:
        """A model the platform owner adds to the catalog and allows for this customer."""
        made = self.owner.post(
            REGION + "/models",
            json={"provider_id": self.provider("test-model"), "name": name, "made_by": "Test model", "kind": kind},
        )
        assert made.status_code == 201, made.text
        self.allow(name)
        return dict(made.json())

    def change(self, deployment: dict[str, Any] | Any, **changes: Any) -> Any:
        record = deployment if isinstance(deployment, dict) else deployment.json()
        path = self.path + f"/deployments/{record['id']}"
        etag = self.admin.get(path).headers["etag"]
        return self.admin.patch(path, json=changes, headers={"If-Match": etag})


@pytest.fixture
def lab(control: Client, services: Services, database: tuple[str, Path], test_model: TestModelServer) -> Lab:
    return Lab(control, services, database, test_model)
