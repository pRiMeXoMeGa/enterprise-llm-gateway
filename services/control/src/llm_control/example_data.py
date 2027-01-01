"""Fills a new, empty copy with the made-up example data from the designs. Optional, and only on request:

    docker compose run --rm example-data

Companies, people and names are made up. The models are the built-in test model's, so every request in the
example could really have been answered on this computer. Nobody gets a password: people sign in only with
accounts they create themselves.
"""

import hashlib
import logging
import os
import random
import secrets
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from llm_control.settings import MigrateSettings
from llm_shared.logs import configure
from llm_shared.region import TRIAL_LOCATION
from llm_shared.settings import SettingsError, load

log = logging.getLogger(__name__)
TEN_PLACES = Decimal("0.0000000001")
MILLION = Decimal(1_000_000)


class ExampleDataRefused(Exception):
    pass


def new_id() -> str:
    return str(uuid.uuid7())


@dataclass
class Model:
    name: str
    kind: str
    input_price: Decimal  # US dollars for one million tokens
    output_price: Decimal
    id: str = ""
    price_id: str = ""


MODELS = {
    "test-chat": Model("test-chat", "chat", Decimal("2.00"), Decimal("10.00")),
    "test-small": Model("test-small", "chat", Decimal("0.20"), Decimal("0.80")),
    "test-embed": Model("test-embed", "embedding", Decimal("0.10"), Decimal("0")),
}

# Organization, people (name, email, role, project) and projects with their teams, as in the designs.
ORGANIZATIONS: list[dict[str, Any]] = [
    {
        "name": "Northwind Trading",
        "slug": "northwind",
        "status": "active",
        "people": [
            ("Mona Nasser", "mona@northwind.example", "organization_admin", None),
            ("Sara Haddad", "sara@northwind.example", "project_admin", "Customer help"),
            ("Omar Khan", "omar@northwind.example", "developer", "Customer help"),
            ("Lina Fares", "lina@northwind.example", "developer", "Customer help"),
            ("Karim Aziz", "karim@northwind.example", "developer", "Legal portal"),
            ("Nadia Rahman", "nadia@northwind.example", "finance_admin", None),
            ("Yusuf Ali", "yusuf@northwind.example", "auditor", None),
        ],
        "projects": {
            "Customer help": {
                "owner": "Sara Haddad",
                "budget": 400,
                "teams": {"Chat team": (["Omar Khan", "Lina Fares"], 150), "Search team": (["Sara Haddad"], 200)},
            },
            "Legal portal": {"owner": "Karim Aziz", "budget": 300, "teams": {"Contracts team": (["Karim Aziz"], 120)}},
        },
        "budget": 1000,
        "requests_per_day": 100,
    },
    {
        "name": "Falcon Logistics",
        "slug": "falcon",
        "status": "active",
        "people": [
            ("Hassan Saleh", "hassan@falcon.example", "organization_admin", None),
            ("Dana Youssef", "dana@falcon.example", "developer", "Shipment help"),
        ],
        "projects": {"Shipment help": {"owner": "Dana Youssef", "budget": 500, "teams": {}}},
        "budget": 800,
        "requests_per_day": 30,
    },
    {
        "name": "Palm Clinics",
        "slug": "palm-clinics",
        "status": "active",
        "people": [],
        "projects": {},
        "invited": "reem@palmclinics.example",
        "budget": 600,
        "requests_per_day": 0,
    },
    {
        "name": "Test organization",
        "slug": "test-org",
        "status": "suspended",
        "people": [
            ("Layla Mansour", "layla@testorg.example", "organization_admin", None),
        ],
        "projects": {},
        "budget": 50,
        "requests_per_day": 0,
    },
]

# Keys of Northwind, as on the Tag coverage page: name, project, team, owner, share of calls, platform tag.
NORTHWIND_KEYS = [
    ("help-chat", "Customer help", "Chat team", "Omar Khan", 45, "customer-portal"),
    ("contract-review", "Legal portal", "Contracts team", "Karim Aziz", 25, "legal-portal"),
    ("nightly-index", "Customer help", "Search team", None, 25, None),  # a service account, without a platform tag
    ("sara-test", "Customer help", None, "Sara Haddad", 5, None),
]


class Loader:
    def __init__(self, c: psycopg.Connection, now: datetime) -> None:
        self.c, self.now, self.random = c, now, random.Random(2026)  # noqa: S311  (made-up data, not secrets)
        self._staff: str | None = None

    def insert(self, table: str, row: dict[str, Any]) -> None:
        cols = ", ".join(row)
        marks = ", ".join(["%s"] * len(row))
        self.c.execute(f"insert into {table} ({cols}) values ({marks})", list(row.values()))  # noqa: S608

    def insert_many(self, table: str, rows: list[dict[str, Any]]) -> None:
        if rows:
            cols = ", ".join(rows[0])
            marks = ", ".join(["%s"] * len(rows[0]))
            with self.c.cursor() as cur:
                cur.executemany(f"insert into {table} ({cols}) values ({marks})", [list(r.values()) for r in rows])  # noqa: S608

    def region(self) -> None:
        # Control wrote the region row on its first start. The example data needs the test model, so trial mode.
        self.c.execute("update ops.region set is_trial = true")
        # A copy that started as a trial already has the test model's place; one that did not gets it here.
        self.c.execute(
            "insert into ops.approved_locations (code, description, checked_at, source_url, trial_only)"
            " values (%s, 'This computer, for trying the product only', %s, 'docs/architecture/regions.md', true)"
            " on conflict (code) do nothing",
            [TRIAL_LOCATION, self.now],
        )

    def add_model(self, m: Model, provider: object) -> None:
        self.insert(
            "catalog.models",
            {
                "id": m.id,
                "provider_id": provider,
                "name": m.name,
                "made_by": "Test model",
                "kind": m.kind,
                "lifecycle": "available",
                "vector_space": m.name if m.kind == "embedding" else None,
            },
        )
        self.insert(
            "catalog.model_capabilities",
            {
                "model_id": m.id,
                "valid_during": f"[{self.now - timedelta(days=90):%Y-%m-%d},)",
                "context_tokens": 32000,
                "max_output_tokens": 4000 if m.kind == "chat" else None,
                "supports_streaming": m.kind == "chat",
            },
        )

    def catalog(self) -> None:
        # The test model is in the starting list of providers since step 1.14: the example data uses that one.
        found = self.c.execute("select id from catalog.providers where code = 'test-model'").fetchone()
        assert found is not None
        provider = found[0]
        for m in MODELS.values():
            m.id, m.price_id = new_id(), new_id()
            # Control loads the catalog of the release at its start: a model already there is used as it is.
            found = self.c.execute(
                "select id from catalog.models where provider_id = %s and name = %s", [provider, m.name]
            ).fetchone()
            if found is not None:
                m.id = found[0]
            else:
                self.add_model(m, provider)
            self.insert(
                "catalog.price_versions",
                {
                    "id": m.price_id,
                    "model_id": m.id,
                    "valid_during": f"[{self.now - timedelta(days=90):%Y-%m-%d},)",
                    "source": "Made-up example price",
                },
            )
            lines = [("input_token", m.input_price)] + ([("output_token", m.output_price)] if m.output_price else [])
            for unit, price in lines:
                self.insert(
                    "catalog.price_lines", {"price_version_id": m.price_id, "unit": unit, "usd_per_million": price}
                )
            # A price gets its lines first, then approval. After approval it can only be ended.
            self.c.execute(
                "update catalog.price_versions set status = 'approved', approved_by = %s, approved_at = %s"
                " where id = %s",
                [self.staff(), self.now, m.price_id],
            )
        self.insert(
            "catalog.exchange_rates",
            {
                "currency": "AED",
                "rate_date": self.now.date(),
                "units_per_usd": Decimal("3.6725"),
                "source": "Made-up example rate",
            },
        )

    def organization(self, spec: dict[str, Any]) -> None:
        org = new_id()
        self.insert(
            "tenancy.organizations",
            {
                "id": org,
                "name": spec["name"],
                "slug": spec["slug"],
                "status": spec["status"],
                "display_currency": "AED",
                "time_zone": "Asia/Dubai",
            },
        )
        people: dict[str, str] = {}
        for name, email, _role, _project in spec["people"]:
            people[name] = new_id()
            self.insert(
                "identity.users",
                {
                    "id": people[name],
                    "display_name": name,
                    "contact_email": email,
                    "status": "active",
                    "last_seen_at": self.now - timedelta(hours=self.random.randint(1, 72)),
                },
            )
            self.insert("tenancy.organization_members", {"organization_id": org, "user_id": people[name]})
        admin = next(iter(people.values()), None)
        self.insert(
            "gateway.budgets",
            {"organization_id": org, "time_zone": "Asia/Dubai", "amount_usd": Decimal(spec["budget"])},
        )
        if invited := spec.get("invited"):
            self.insert(
                "tenancy.invitations",
                {
                    "organization_id": org,
                    "email": invited,
                    "role_code": "organization_admin",
                    "token_hash": hashlib.sha256(secrets.token_bytes(32)).digest(),
                    "invited_by": self.staff(),
                    "expires_at": self.now + timedelta(days=7),
                },
            )
        if not spec["projects"] or admin is None:
            return

        for m in MODELS.values():
            self.insert("gateway.organization_models", {"organization_id": org, "model_id": m.id})
        sub, account = new_id(), new_id()
        self.insert(
            "gateway.provider_subscriptions",
            {"organization_id": org, "id": sub, "provider_id": self.provider_id(), "name": "Test model"},
        )
        self.insert(
            "gateway.provider_accounts",
            {
                "organization_id": org,
                "id": account,
                "subscription_id": sub,
                "name": "Test model",
                "connection_type": "test_model",
                "sign_in_method": "private_network",
                "is_self_hosted": True,
                "endpoint_host": "test-model:8010",
                "base_path": "/v1",
                "plain_http": True,  # the built-in test model has no TLS, and needs no key
                "owner_id": admin,
            },
        )
        deployments = {}
        for m in MODELS.values():
            deployments[m.name] = new_id()
            self.insert(
                "gateway.deployments",
                {
                    "organization_id": org,
                    "id": deployments[m.name],
                    "account_id": account,
                    "model_id": m.id,
                    "provider_model_name": m.name,
                    "accepts_formats": ["embeddings"] if m.kind == "embedding" else ["chat_completions", "responses"],
                    "processing_location": "this-computer",
                    "status": "enabled",
                    "approved_by": admin,
                    "approved_at": self.now,
                },
            )
        routes = {
            "chat-default": ["test-chat", "test-small"],
            "search-index": ["test-embed"],
            "contracts-long": ["test-chat"],
        }
        route_ids = {}
        for route, models in routes.items():
            route_ids[route] = new_id()
            self.insert("gateway.routes", {"organization_id": org, "id": route_ids[route], "name": route})
            for step, name in enumerate(models, start=1):
                self.insert(
                    "gateway.route_targets",
                    {
                        "organization_id": org,
                        "route_id": route_ids[route],
                        "step": step,
                        "deployment_id": deployments[name],
                    },
                )

        projects, teams = {}, {}
        for pname, p in spec["projects"].items():
            projects[pname] = new_id()
            self.insert(
                "tenancy.projects",
                {"organization_id": org, "id": projects[pname], "name": pname, "owner_id": people[p["owner"]]},
            )
            self.insert(
                "gateway.budgets",
                {
                    "organization_id": org,
                    "project_id": projects[pname],
                    "time_zone": "Asia/Dubai",
                    "amount_usd": Decimal(p["budget"]),
                },
            )
            for m in MODELS.values():
                self.insert(
                    "gateway.project_models", {"organization_id": org, "project_id": projects[pname], "model_id": m.id}
                )
            for route in route_ids.values():
                self.insert(
                    "gateway.project_routes", {"organization_id": org, "project_id": projects[pname], "route_id": route}
                )
            for tname, (members, budget) in p["teams"].items():
                teams[tname] = new_id()
                self.insert(
                    "tenancy.teams",
                    {"organization_id": org, "id": teams[tname], "project_id": projects[pname], "name": tname},
                )
                self.insert(
                    "gateway.budgets",
                    {
                        "organization_id": org,
                        "project_id": projects[pname],
                        "team_id": teams[tname],
                        "time_zone": "Asia/Dubai",
                        "amount_usd": Decimal(budget),
                    },
                )
                for i, member in enumerate(members):
                    self.insert(
                        "tenancy.team_members",
                        {"organization_id": org, "team_id": teams[tname], "user_id": people[member], "is_lead": i == 0},
                    )
        for name, _email, role, project in spec["people"]:
            self.insert(
                "tenancy.role_assignments",
                {
                    "organization_id": org,
                    "user_id": people[name],
                    "role_code": role,
                    "project_id": projects.get(project) if project else None,
                    "granted_by": admin,
                },
            )

        keys = (
            NORTHWIND_KEYS
            if spec["slug"] == "northwind"
            else [("shipment-help", "Shipment help", None, spec["people"][1][0], 100, "shipment-portal")]
        )
        tags: dict[str, dict[str, str]] = {kind: {} for kind in ("platform", "api_operation")}
        for kind, names in (
            ("platform", ["customer-portal", "legal-portal", "shipment-portal"]),
            ("api_operation", ["answer-question", "summarise", "index-documents"]),
        ):
            for n in names:
                tags[kind][n] = new_id()
                self.insert(
                    "usage.tag_values",
                    {"organization_id": org, "id": tags[kind][n], "kind": kind, "name": n, "status": "approved"},
                )
        self.insert(
            "usage.tag_rules", {"organization_id": org, "kind": "platform", "level": "warning", "changed_by": admin}
        )

        key_rows = []
        for kname, pname, tname, owner, share, platform in keys:
            key, account_id = new_id(), None
            if owner is None:
                account_id = new_id()
                self.insert(
                    "tenancy.service_accounts",
                    {
                        "organization_id": org,
                        "id": account_id,
                        "project_id": projects[pname],
                        "name": "Index job",
                        "owner_id": people[spec["projects"][pname]["owner"]],
                    },
                )
            token = secrets.token_urlsafe(24)
            self.insert(
                "gateway.api_keys",
                {
                    "organization_id": org,
                    "id": key,
                    "project_id": projects[pname],
                    "team_id": teams.get(tname) if tname else None,
                    "user_id": people[owner] if owner else None,
                    "service_account_id": account_id,
                    "name": kname,
                    "key_prefix": "gw_uae_",
                    "last_four": token[-4:],
                    "key_hash": hashlib.sha256(token.encode()).digest(),
                    "created_by": admin,
                    "expires_at": self.now + timedelta(days=5 if kname == "nightly-index" else 90),
                },
            )
            key_rows.append(
                {
                    "id": key,
                    "project": projects[pname],
                    "team": teams.get(tname) if tname else None,
                    "user": people[owner] if owner else None,
                    "service_account": account_id,
                    "share": share,
                    "platform": tags["platform"].get(platform) if platform else None,
                    "embedding": kname == "nightly-index",
                    "route": "search-index"
                    if kname == "nightly-index"
                    else ("contracts-long" if kname == "contract-review" else "chat-default"),
                }
            )
        self.requests(org, spec["requests_per_day"], key_rows, route_ids, deployments, tags["api_operation"])

    def staff(self) -> str:
        """Who approved the example prices and sent the example invitation. A made-up person with no rights and
        no password. Never a platform owner, because the real first setup works only while there is none."""
        if self._staff is None:
            self._staff = new_id()
            self.insert(
                "identity.users",
                {
                    "id": self._staff,
                    "display_name": "Example platform staff",
                    "contact_email": "staff@example.com",
                    "status": "active",
                },
            )
        return self._staff

    def provider_id(self) -> str:
        row = self.c.execute("select id from catalog.providers where code = 'test-model'").fetchone()
        assert row is not None
        return str(row[0])

    def requests(
        self,
        org: str,
        per_day: int,
        keys: list[dict[str, Any]],
        routes: dict[str, str],
        deployments: dict[str, str],
        operations: dict[str, str],
    ) -> None:
        requests, attempts, lines = [], [], []
        r = self.random
        for day in range(30):
            for _ in range(per_day):
                key = r.choices(keys, weights=[k["share"] for k in keys])[0]
                started = self.now - timedelta(days=day, seconds=r.randint(0, 86_399))
                chain = (
                    ["test-embed"]
                    if key["embedding"]
                    else (["test-chat", "test-small"] if key["route"] == "chat-default" else ["test-chat"])
                )
                rid, roll = new_id(), r.random()
                # Most calls work at once. Some are rescued by the second model; a few fail on every model.
                failures = 0 if roll > 0.06 or len(chain) == 1 else (1 if roll > 0.01 else 2)
                input_tokens, output_tokens = r.randint(200, 1500), 0 if key["embedding"] else r.randint(50, 400)
                total_cost, total_ms, final = Decimal(0), 0, None
                for n, model_name in enumerate(chain[: failures + 1], start=1):
                    m, ok = MODELS[model_name], n > failures
                    model_ms = r.randint(300, 2500) if ok else r.randint(40, 200)
                    aid = new_id()
                    cost = Decimal(0)
                    if ok:
                        units = [
                            ("input_token", input_tokens, m.input_price),
                            ("output_token", output_tokens, m.output_price),
                        ]
                        for unit, qty, price in units:
                            if qty and price:
                                line_cost = (Decimal(qty) * price / MILLION).quantize(TEN_PLACES)
                                cost += line_cost
                                lines.append(
                                    {
                                        "organization_id": org,
                                        "attempt_id": aid,
                                        "unit": unit,
                                        "quantity": Decimal(qty),
                                        "cost_usd": line_cost,
                                    }
                                )
                        final = m.id
                    attempts.append(
                        {
                            "organization_id": org,
                            "id": aid,
                            "request_id": rid,
                            "attempt_number": n,
                            "stage": "first" if n == 1 else "fallback",
                            "deployment_id": deployments[model_name],
                            "processing_location": "this-computer",
                            "succeeded": ok,
                            "provider_status": 200 if ok else 503,
                            "error_type": None if ok else "provider_outage",
                            "started_at": started + timedelta(milliseconds=total_ms),
                            "model_ms": model_ms,
                            "price_version_id": m.price_id if ok else None,
                            "cost_usd": cost,
                        }
                    )
                    total_cost += cost
                    total_ms += model_ms
                worked = final is not None
                requests.append(
                    {
                        "organization_id": org,
                        "id": rid,
                        "project_id": key["project"],
                        "team_id": key["team"],
                        "user_id": key["user"],
                        "service_account_id": key["service_account"],
                        "api_key_id": key["id"],
                        "kind": "embedding" if key["embedding"] else "chat",
                        "source": "api",
                        "api_format": "embeddings" if key["embedding"] else "chat_completions",
                        "gateway_environment": "production",
                        "requested_name": key["route"],
                        "route_id": routes[key["route"]],
                        "final_model_id": final,
                        "outcome": "success" if worked else "failed",
                        "gateway_status": 200 if worked else 503,
                        "error_type": None if worked else "provider_outage",
                        "error_code": None if worked else "provider_unavailable",
                        "finish_reason": "stop" if worked else None,
                        "started_at": started,
                        "total_ms": total_ms + r.randint(2, 6),
                        "attempt_count": failures + (1 if worked else 0),
                        "input_tokens": input_tokens if worked else 0,
                        "output_tokens": output_tokens if worked else 0,
                        "cost_usd": total_cost,
                        "platform_id": key["platform"],
                        "api_operation_id": r.choice(list(operations.values())),
                        "run_id": uuid.uuid4().hex,
                        "run_id_was_created": True,
                    }
                )
        self.insert_many("usage.requests", requests)
        self.insert_many("usage.attempts", attempts)
        self.insert_many("usage.cost_lines", lines)


def load_example_data(*, host: str, port: int, database: str, owner: str, owner_password: str) -> None:
    with psycopg.connect(host=host, port=port, dbname=database, user=owner, password=owner_password) as c:
        row = c.execute("select exists (select from tenancy.organizations), exists (select from ops.region)").fetchone()
        if row and row[0]:
            raise ExampleDataRefused("The database already holds data. Example data goes only into a new, empty copy.")
        if row and not row[1]:
            raise ExampleDataRefused("Start the product once first, so Control can set up the region.")
        loader = Loader(c, datetime.now(UTC))
        loader.region()
        loader.catalog()
        for spec in ORGANIZATIONS:
            loader.organization(spec)
        c.execute(
            "insert into ops.audit_events (position, actor_kind, action, is_write, resource_kind, after_value,"
            " previous_hash, entry_hash) values (0, 'system', 'example_data.load', true, 'example_data', %s, '', '')",
            [Jsonb({"organizations": len(ORGANIZATIONS)})],
        )


def main() -> None:
    try:
        s = load(MigrateSettings, os.environ)
    except SettingsError as e:
        print(f"example-data: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    configure("example-data", s.log_level)
    try:
        load_example_data(
            host=s.database_host,
            port=s.database_port,
            database=s.database_name,
            owner=s.database_owner,
            owner_password=s.database_owner_password.get_secret_value(),
        )
    except ExampleDataRefused as e:
        print(f"example-data: {e}", file=sys.stderr)
        raise SystemExit(1) from None
    log.info("The made-up example data is loaded")


if __name__ == "__main__":
    main()
