# LLM Gateway

One secure front door for every AI model a company uses, from OpenAI, Claude, Azure and Amazon to open models it hosts itself: a single API, two ways to sign in, and full control over access, cost and reliability.

**Goal:** a ready-to-use repository. Once built, anyone can fork it and run it without outside accounts, then add their own AI providers, web address and email service as settings.

**Status:** the designs are complete, and building has started. The frame of every part runs, but no AI call works yet. See [Progress](docs/build-plan/progress.md). Deployment is planned separately.

## Try it

You need only Docker. No outside account, and no password to choose: each copy creates its own on the first start.

```bash
docker compose up --build --wait
```

Then open <http://localhost:8080>. A built-in test model gives made-up answers through the Gateway at <http://localhost:8000>, with a key made in the website, and a local mailbox shows every mail at <http://localhost:8025>. To add the made-up example data: `docker compose run --rm example-data`. To stop: `docker compose down`. To help build it, read [Contributing](CONTRIBUTING.md). To report a weakness, read [Security](SECURITY.md).

## Documents

| Document | What it covers |
| --- | --- |
| [Feature list](docs/feature-list.md) | All 47 features, numbered and grouped by release |
| [Decisions](docs/decisions.md) | What is decided and what is still open |
| [Feature specification](docs/feature-specification.md) | Every page and module in detail |
| [Extended features](docs/extended-features.md) | Features 33 to 47: contents, rules, dependencies and finish line |
| [Feature enhancements](docs/feature-enhancements.md) | 14 ideas for later, not yet approved |
| [Identity and access](docs/identity-and-access.md) | Microsoft sign-in, email and password, sessions, tokens and roles |
| [Screens](docs/screens.md) | Designs for the pages of the first release, with [editable design files](design/) |
| [Dashboard formulas](docs/dashboard-formulas.md) | The exact meaning of every number |
| [Security plan](docs/security-plan.md) | Likely attacks, protections and what must be true before launch |
| [Test plan](docs/test-plan.md) | What is tested, when, and what must pass |
| [Gateway core](docs/gateway-core.md) | Request path, retries, limits, security and operations |
| [Backend architecture](docs/architecture/backend-architecture.md) | Services, data stores, how they communicate, and the options considered |
| [Gateway inner workings](docs/architecture/gateway-internals.md) | Settings, budgets, limits, retries and what happens when a part fails |
| [Regions](docs/architecture/regions.md) | What stays inside each region, and which models run there |
| [Database](docs/architecture/database.md) | Tables, how customers are kept apart, and test results |
| [API](docs/architecture/api.md) | What applications and the admin website can call, errors, and test results |
| [Providers](docs/architecture/providers.md) | How each provider connects, models we host ourselves, and what runs in each region |
| [Tech stack](docs/architecture/tech-stack.md) | Languages, tools, why they were chosen, and test results |
| [Languages](docs/architecture/languages.md) | How Arabic and other languages can be added without changing the code |
| [API files](api/) | Machine-readable [Gateway API](api/gateway.openapi.yaml) and [Control API](api/control.openapi.yaml) |
| [Database files](database/schema.sql) | The table definitions, with [rule checks](database/tests/checks.sql) and a [one-year traffic test](database/tests/one-year-of-traffic.sql) |
| [Design rules](docs/design-rules.md) | Rules for correct figures and effective controls |
| [Build plan](docs/build-plan/README.md) | 80 detailed steps for Claude Code, plus a plan for the 14 later ideas |
| [Build order](docs/build-order.md) | Three releases and the tests to pass before launch |
| [Reference analysis](docs/reference/reference-analysis.md) | Problems and gaps found in an existing gateway, with the rule to build instead |
| [Research report](docs/reference/research-report.md) | Competitor comparison, sign-in research, suggested architecture and data model, with sources |

## Backend architecture

![Backend architecture: one full copy per region, two services in each](diagrams/backend-architecture.svg)

## Main database

![The most important database tables and how they connect](diagrams/database.svg)

## APIs

![Two APIs: one for applications, one for the admin website](diagrams/api.svg)

## Request path

![Request path in nine steps](diagrams/request-path.svg)

## Request tags

![Request tags: ownership and cause](diagrams/request-tags.svg)

## Next steps

1. Build release 1, following the [build order](docs/build-order.md), when the project owner decides
2. Deployment plan, handled separately by the project owner

## License

[MIT](LICENSE): free for anyone to use, change, share and sell.
