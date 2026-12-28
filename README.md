# Enterprise LLM gateway

One secure front door for every AI model a company uses: a single API, two ways to sign in, and full control over access, cost and reliability.

**Status:** requirements and the first backend architecture are written. Database and API design come next.

## Documents

| Document | What it covers |
| --- | --- |
| [Feature list](docs/feature-list.md) | All 47 features, numbered and grouped by release |
| [Feature specification](docs/feature-specification.md) | Every page and module in detail |
| [Extended features](docs/extended-features.md) | Features 33 to 47: contents, rules, dependencies and finish line |
| [Identity and access](docs/identity-and-access.md) | Microsoft sign-in, email and password, sessions, tokens and roles |
| [Gateway core](docs/gateway-core.md) | Request path, retries, limits, security and operations |
| [Backend architecture](docs/architecture/backend-architecture.md) | Services, data stores, how they communicate, and the options considered |
| [Regions](docs/architecture/regions.md) | What stays inside each region, and which models run there |
| [Design rules](docs/design-rules.md) | Rules for correct figures and effective controls |
| [Build order](docs/build-order.md) | Three releases and the tests to pass before launch |
| [Reference analysis](docs/reference/reference-analysis.md) | Problems and gaps found in an existing gateway, with the rule to build instead |
| [Research report](docs/reference/research-report.md) | Competitor comparison, sign-in research, suggested architecture and data model, with sources |

## Backend architecture

![Backend architecture: one full copy per region, two services in each](diagrams/backend-architecture.svg)

## Request path

![Request path in nine steps](diagrams/request-path.svg)

## Request tags

![Request tags: ownership and cause](diagrams/request-tags.svg)

## Next steps

1. Database design
2. API design
3. Tech stack
4. Deployment
