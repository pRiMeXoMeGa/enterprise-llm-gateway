# Database

Each region has one PostgreSQL database holding people, customers, settings, usage and the audit log. This design covers release 1. The full table definitions are in [schema.sql](../../database/schema.sql).

![The most important database tables and how they connect](../../diagrams/database.svg)

## Main decisions

| Decision | Reason |
| --- | --- |
| PostgreSQL | One product covers settings, money and reports, and can hide each customer's rows from the others |
| One database per region | Nothing is shared, so no customer data can leave through the database |
| One database for all customers in a region | Far less to run than one per customer, with separation enforced by the database itself |
| Requests and attempts in separate tables | A retry never counts as a second request |
| Costs stored in US dollars | Providers mostly charge in dollars; other currencies are converted for display |
| No summary tables at launch | One year of expected traffic is fast enough without them |
| The Gateway has no database login | It reads published settings and writes to the queue, so a stolen Gateway login exposes no database |

## Tables

There are 74 tables in six groups.

| Group | Tables | What it holds |
| --- | --- | --- |
| `identity` | 10 | People, Microsoft identities, passwords, second factors, sessions, refresh tokens, platform owners, the first-setup link |
| `tenancy` | 19 | Organizations, projects, teams, roles, service accounts and their cloud sign-in, invitations, access requests, access reviews |
| `catalog` | 6 | Providers, models, abilities, prices with dates, exchange rates |
| `gateway` | 16 | Models each organization may use, provider accounts, credentials, deployments and their tested abilities, routes and the projects that may call them, API keys, limits, budgets, emergency stops |
| `usage` | 10 | Tags and tag rules, requests, attempts, cost lines, hosting costs, warnings, prompts and replies, playground chats |
| `ops` | 13 | Region settings, signed settings releases and backups, health checks, alert rules with their channels and recipients, alerts, notifications, audit log, jobs |

## How a request is stored

1. The Gateway gives the request an ID, reserves its estimated cost and calls the model.
2. When the reply ends, the Gateway puts one usage record on the queue.
3. The Worker saves the request, each attempt and its cost lines together, then removes the record from the queue.
4. If the same record arrives twice, the second copy is ignored because the ID already exists.

An attempt keeps a link to the exact price it used, so later price changes never alter old costs. If no price was known, the cost stays empty instead of showing zero. For a model we host ourselves, see [Providers](providers.md).

## Rules the database enforces

These hold even if the application has a bug.

| Rule | How |
| --- | --- |
| A team budget or key stays in the team's own project | The team and project are linked together |
| Customers cannot see each other | Every customer table has row-level security. With no organization set, nothing is visible |
| Records cannot point at another customer | Every link between customer tables includes the organization |
| Models outside the region cannot be added | A deployment must use an approved processing location |
| An organization uses only the models it was given | Deployments, projects and keys must stay inside the list the platform owner set |
| The built-in test model is only for trying the product | It and its location work only in trial mode, and trial mode cannot end while it is in use |
| Nobody decides about their own access in the yearly check | The decision is refused, and nobody can be named to review themselves |
| The first-setup link works once, for one hour | Only one link is open at a time, and a used link names the owner it created |
| Nobody approves their own access request | The decision is refused if both people are the same |
| Lifting a security stop needs a second person | The same check on emergency stops |
| Old prices stay fixed, with one price at a time | An approved price can only be ended, never edited, and approved periods cannot overlap |
| Refresh tokens work once | A session can hold only one unused token |
| A link to confirm an address decides the password | Only such a link may carry a password, and only as an Argon2id hash |
| The audit log cannot be edited | Changes are refused, and each entry carries a fingerprint of the one before it |

The fingerprints reveal an edited or missing entry inside the log, but not entries cut from the end. The newest fingerprint must therefore be copied to separate storage in the same region every hour.

Entries of one log are numbered one after the other, so each new entry waits for the one before. It first locks its organization and only then the log, the same order as every change to an organization. Two changes therefore never wait for each other.

## Who can read what

Each part of the application signs in with its own database login.

| Login | Can use | Cannot see |
| --- | --- | --- |
| Sign-in | People, passwords, sessions, roles | Usage, provider accounts |
| Admin website | One organization's settings and usage | Passwords, sessions, prompts in the log |
| Prompt reader | Saved prompts of one organization, with each view logged | Everything else except request records |
| Worker | One organization at a time, to save usage | Passwords, sessions |
| Dashboards | Read-only usage and cost | Prompts, credentials, API keys |
| Platform owner | Settings of all organizations in the region, plus totals of requests and cost for each organization and the names of emergency accounts, through two read-only functions | Single requests, prompts, passwords |

Passwords use Argon2id. API keys and tokens are stored only as fingerprints. Provider secrets stay in the key vault, and the database holds just their address.

## What is kept elsewhere

| Place | What it holds |
| --- | --- |
| Fast store | Live limit and budget counters, cost reservations, circuit breakers, published settings, repeat-request keys and the usage queue |
| Key vault | Provider secrets and encryption keys |
| File storage | Uploaded images, audio and documents, plus backups |

- The queue must save to disk. If it cannot be reached, each Gateway copy keeps records on its own disk and sends them later.
- Live counters can be rebuilt from the request records after a failure.

## How long data is kept

A legal adviser should confirm these periods for each region.

| Data | Kept for |
| --- | --- |
| Prompts and replies | Off by default; 30 days when switched on, set per project |
| Request and cost records | 24 months for now, and can be changed for each organization |
| Health checks | 30 days |
| Audit log | Never deleted in release 1 |

When a person is erased, their name, email and sign-in details are removed. Usage totals stay, linked to an anonymous ID.

## Test results

Rules tested on December 30, 2026, on PostgreSQL 18.7. Speed tested on December 28, 2026, on PostgreSQL 16.

**Rules:** all 102 checks passed. They try to break the rules above, including reading another customer's data, adding a model outside the region and changing the audit log.

**Speed:** one year of made-up traffic, 1.8 million requests at 5,000 a day, used 2.6 GB. These times are from a small two-processor test computer, with one person using it.

| Question | Time |
| --- | --- |
| Overview, last 24 hours | 0.05 s |
| Overview, last 30 days | 0.15 s |
| Overview, last 90 days | 0.4 s |
| Daily cost by project, 90 days | 0.4 s |
| Cost by type, 30 days | 1.1 s |
| Find one run | under 0.01 s |

Add summary tables when a common dashboard takes more than two seconds. Build them in 15-minute steps, because India's time zone is offset by a half hour and hourly totals cannot be regrouped into Indian days.

### Run the tests

The easiest way is the same as in GitHub Actions, with a throwaway database:

```bash
eval "$(sh infrastructure/ci/start-test-services.sh)"
sh infrastructure/ci/design-checks.sh
```

Or by hand. Use a new, empty database for each test, never a real one.

```bash
createdb gateway_checks
psql -v ON_ERROR_STOP=1 -1 -d gateway_checks -f database/schema.sql
psql -v ON_ERROR_STOP=1 -d gateway_checks -f database/tests/checks.sql

createdb gateway_speed
psql -v ON_ERROR_STOP=1 -1 -d gateway_speed -f database/schema.sql
psql -d gateway_speed -f database/tests/one-year-of-traffic.sql
```

## Changes to the database

Every change goes through Alembic, in `database/migrations/versions`. The first change, `0001`, is a frozen copy of `schema.sql` as designed in step 1.01. `0002` lets a link to confirm an address carry the password of its own sign-up. A later change gets a new file, and `schema.sql` is changed the same way: a test builds a database both ways and requires them to be equal.

The change step runs as the database owner. It then gives each login its own random password, created on the first start. The services never use the owner.

## Later releases

New features add tables and should not need changes to the main ones.

| Release | Feature | New tables |
| --- | --- | --- |
| 2 | Company identity (19) | Automatic user removal records |
| 2 | Guardrails (20) | Policies, findings |
| 2 | Response caching (21) | Cache settings; replies stay in the fast store |
| 2 | Routing rules (22) | Conditions on existing routes |
| 2 | Chargeback (25) | Statements, provider invoices |
| 2 | Prompt library (36) | Prompts, versions, test cases |
| 2 | Batch jobs (37) | Jobs, job rows |
| 2 | Safe model changes (39) | Experiments, results |
| 2 | Runaway agent protection (44) | Runs, run limits |
| 3 | Agent and MCP gateway (28) | Tools, permissions, tool calls |
| 3 | Quality scoring (29) | Ratings, scores |

## Still to decide

- How long to keep the audit log after release 1.
