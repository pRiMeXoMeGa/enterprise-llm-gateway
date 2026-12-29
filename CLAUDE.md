# LLM Gateway: instructions for Claude Code

One secure front door for every AI model a company uses. The goal is a repository that anyone can fork and run without outside accounts, then extend with settings.

## Start here

1. `docs/build-plan/README.md`: how to work
2. `docs/build-plan/progress.md`: what is done and what comes next
3. The step itself, and the documents it links to

Do one step at a time, in order. Stop after each step and wait for the owner. Do not start a later idea (E1 to E14) unless the owner names it.

## What it is made of

- `services/gateway`: answers AI calls. It has no database login and never waits for Control.
- `services/control`: sign-in, settings and reports. Worker and Reporting live inside it as separate modules.
- `packages/shared`: settings, usage record, error codes.
- `web/admin`: website in React, TypeScript, shadcn/ui and Recharts.
- PostgreSQL 18, Valkey 9, Python 3.14 with FastAPI. Reasons are in `docs/architecture/tech-stack.md`.

These folders exist from step 1.02 on, together with `database/migrations` and `infrastructure`.

## Rules that never bend

- **Customers stay separate.** Every customer table has `organization_id` and row-level security. Every operation has a test in which customer A tries to reach customer B and fails.
- **Data stays in its region.** No call to an address outside the region's list. No fallback, backup, log or email to another region.
- **No secrets or prompts** in code, logs, traces, errors, tests, pictures or commits. This repository is public.
- **Money is exact.** Decimal numbers, never floating point. Reserve before the call, correct afterwards.
- **A request is not an attempt.** Count them separately, everywhere.
- **Every change leaves an audit entry,** saved together with the change.
- **Every setting has a safe start value.** Never a default password. Never a needed outside account.
- **One formula, one place.** Take it from `docs/dashboard-formulas.md`.
- **No fixed text in page code.** Use the language files, and `start` and `end` instead of `left` and `right`.

## How to write code here

- Tests first. A step without passing tests is not finished.
- Prefer clear and short over clever. Small modules, full types, no unused code.
- Use few libraries. Before adding one, check its license, age and upkeep, and say why it is needed. Take the newest stable version that is at least a week old, and keep the lock file.
- Check the current official documents before using a provider, library or standard. What you remember may be old.
- Change the database only through a migration. Never edit one that was released.
- Change the API file together with the code. A test compares them.
- Never switch off, skip or weaken a test, check or security rule to get a green result. Say what fails instead.

## Ask the owner before

- a choice that the documents do not answer and that is hard to change later
- a new outside service, a new language or a library that many files would use
- anything that costs money, creates a cloud resource or uses a real account
- deleting data, rewriting git history or changing who can see the repository
- moving away from a decision in `docs/decisions.md`

## Words

Write for people who are not experts, on pages and in documents: plain words, short sentences, no internal names. Names of people and companies in examples are always made up.

## Commands

Run from the repository root. Details are in `CONTRIBUTING.md`.

| Task | Command |
| --- | --- |
| Start | `docker compose up --build --wait` |
| Stop | `docker compose down` (add `--volumes` to delete data and secrets) |
| Python checks | `uv run ruff format --check . && uv run ruff check . && uv run mypy` |
| Test database, Valkey and mailbox | `eval "$(sh infrastructure/ci/start-test-services.sh)"` |
| All Python tests | `REQUIRE_SERVICES=1 uv run pytest` |
| One test | `uv run pytest path/to/test_file.py::test_name` |
| Design checks | `sh infrastructure/ci/design-checks.sh` |
| Website checks | `cd web/admin && pnpm run check && pnpm run build && pnpm run test && pnpm run e2e` |
| Database change | A new file in `database/migrations/versions`, the same change in `database/schema.sql`, then rebuild the API file |
| Example data | `docker compose run --rm example-data` (once, into a new, empty copy) |
