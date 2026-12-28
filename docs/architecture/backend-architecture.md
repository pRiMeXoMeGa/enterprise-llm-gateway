# Backend architecture

Each region runs its own complete copy of the backend, starting with the UAE. See [Regions](regions.md). Every copy has two services, Gateway and Control. Two parts of Control, Worker and Reporting, can become services of their own when traffic grows.

![Backend architecture: one full copy per region, two services in each](../../diagrams/backend-architecture.svg)

## Starting facts

| Question | Answer |
| --- | --- |
| Who builds it | One developer, working with Claude |
| Expected load in the first year | About 5,000 requests a day |
| Data location | Inside each region, including prompts sent to AI providers |
| Regions | UAE first, then EU, India and US |

## Services

| Service | What it does | Copies |
| --- | --- | --- |
| Gateway | Checks the key, limits and safety rules, calls the model, and handles retries and fallback | Two, so one can fail |
| Control | Sign-in, users, roles, keys, budgets, prices, approvals and audit log | One to start; chosen in the deployment plan |

### Parts inside Control

| Part | What it does | Move it out when |
| --- | --- | --- |
| Worker | Cost totals, alerts, model discovery and batch jobs | Background jobs fall behind |
| Reporting | Answers dashboard questions | Dashboards slow the admin website |

Each part keeps to its own module, so moving it out later does not need a rewrite. Guardrails (release 2) and the agent and MCP gateway (release 3) may also become separate services.

## Data stores

| Store | What it holds |
| --- | --- |
| Main database | Users, keys, prices, settings, audit log and report data |
| Small fast store | Live counters for limits and budgets, and the event queue |

See [Gateway inner workings](gateway-internals.md) for how each call is handled, [Database](database.md) for the tables and rules, [API](api.md) for how applications and the admin website connect, [Providers](providers.md) for the models behind it, and [Tech stack](tech-stack.md) for the tools used to build it.

## How the parts communicate

| From | To | How | Does a request wait? |
| --- | --- | --- | --- |
| Your apps | Gateway | HTTPS, with streaming | Yes |
| Gateway | AI providers | HTTPS, with streaming | Yes |
| Gateway | Shared counters | Direct call | Yes, briefly |
| Admin website | Control | HTTPS | Not part of a model call |
| Control | Gateway | Published settings, kept as a local copy | No |
| Gateway | Event queue | Usage record | No |
| Event queue | Worker part | Read in the background | No |

## Rules

- The Gateway never waits for Control, Worker or Reporting during a model call.
- The Gateway keeps its own copy of the settings, so model calls continue if Control stops.
- The estimated cost is reserved from the budget before each call, so budgets are not overspent.
- Only models that process requests inside the same region may be used.
- Fallback, backups and logs stay in the same region.
- Regions share no database and never call each other.

## Options considered

| Option | For | Against |
| --- | --- | --- |
| One large service | Simplest to build and release | A slow report can stop live AI traffic |
| **Two services first (chosen)** | Live traffic is protected, with very little to run | A heavy report can slow the admin website |
| Four services from day one | Reports cannot slow the admin website | Extra work that 5,000 requests a day does not need |
| Many small services | Each part grows on its own | More delay, harder debugging and more work to run |
