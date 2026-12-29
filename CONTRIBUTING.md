# Contributing

Thank you for helping. This page says how to start the product, run the checks and send a change.

## What you need

- Docker with Compose 2.24 or later
- For working on the code: [uv](https://docs.astral.sh/uv/) 0.14.0, and Node.js 24 with pnpm 12.30.1

You need no outside account. Passwords are created at random on the first start.

## Start and stop

```bash
docker compose up --build --wait   # start everything; done when every service is ready
docker compose down                # stop, and keep the data
docker compose down --volumes      # stop, and delete the data and the secrets
```

| Address | What |
| --- | --- |
| <http://localhost:8080> | Admin website |
| <http://localhost:8000> | Gateway, for applications |

Both are open only to your own computer. To change a setting, copy `.env.example` to `.env`.

## Checks

```bash
uv sync --locked --all-groups               # install the Python tools
uv run ruff format --check . && uv run ruff check . && uv run mypy

eval "$(sh infrastructure/ci/start-test-services.sh)"   # a throwaway database and Valkey
REQUIRE_SERVICES=1 uv run pytest            # all Python tests
uv run pytest services/gateway/tests/test_gateway.py::test_the_gateway_has_no_database_settings   # one test
sh infrastructure/ci/design-checks.sh       # database rules, API files and providers

cd web/admin && pnpm install --frozen-lockfile
pnpm run check && pnpm run build && pnpm run test && pnpm run e2e
```

Without the test database, the tests that need it are skipped. GitHub Actions always runs them.

## Database changes

Change the database only through a new file in `database/migrations/versions`. Never edit one that was
released. Change `database/schema.sql` in the same way: a test checks that both build the same database.
After a change, rebuild the Control API file with `api/tools/build_control_api.py`, as
[API](docs/architecture/api.md#run-the-tests) explains.

## Rules

The rules in [CLAUDE.md](CLAUDE.md) apply to everyone. The most important ones:

- Customers stay separate, and data stays in its region.
- No secrets or prompts in code, logs, tests, pictures or commits. This repository is public.
- Tests first. Never switch off or weaken a check to get a green result.
- Few libraries, with exact versions that have been out for at least a week.
- Names of people and companies in examples are made up.

## Sending a change

Make a branch, and open a pull request into `dev`. Every check must pass. Say what you changed, how you
tested it, and what is still open.

To report a weakness, do not open a public issue. See [SECURITY.md](SECURITY.md).
