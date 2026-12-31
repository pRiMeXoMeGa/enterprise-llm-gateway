# Tech stack

Python for both services, TypeScript for the admin website, PostgreSQL for lasting data and Valkey for live counters. Every piece is open source and runs in containers, so no region is tied to one cloud.

## Choices

| Part | Choice | Why |
| --- | --- | --- |
| Gateway and Control | Python 3.14 with FastAPI | It has official libraries for every provider, and it produces the API file from the code |
| Admin website | TypeScript, React and Vite | Large choice of ready parts, and no extra server to run |
| Main database | PostgreSQL 18 | Already designed and tested; offered as a managed service on Azure |
| Fast store and queue | Valkey 9, using only commands that Redis also has | One small service for counters and queue; managed Redis can replace it |
| Secrets | The cloud's own key vault | Secrets never sit in the database or the code |
| Packaging | Docker containers | The same release runs in every region |
| Cloud setup | Terraform | A new region is created from settings, not by hand |
| Tests and releases | GitHub Actions | Already next to the code; it must never hold customer data |
| Website server | nginx, as its own unprivileged user | Serves the built pages and passes `/api` to Control, so the browser sees one address |
| Scans | gitleaks for secrets, OSV-Scanner for libraries, Trivy for images | Open source, and need no account |

## Main libraries

| Job | Library |
| --- | --- |
| Check requests and settings | Pydantic |
| Call AI providers | httpx |
| Use the database | psycopg and SQLAlchemy; Alembic for changes to tables |
| Microsoft sign-in | joserfc, from the Authlib project, to check tokens; dnspython to prove company domains |
| Passwords and second factor | argon2-cffi, PyOTP; webauthn for passkeys in release 2 |
| Encryption | cryptography, for the local secret store and later for prompts and second factors |
| Azure Key Vault | azure-keyvault-secrets and azure-identity, Microsoft's own libraries (MIT). Only the machine's managed identity signs in |
| Tracing and measurements | OpenTelemetry |
| Python quality checks | uv, Ruff, mypy, pytest |
| Website pages and data | TanStack Router, TanStack Query, openapi-fetch |
| Website format and lint | Biome: one tool instead of ESLint and Prettier |
| Website components | shadcn/ui on Base UI, styled with Tailwind CSS |
| Website charts | Recharts, through the chart parts of shadcn/ui |
| Website languages | i18next, see [Languages](languages.md) |
| Website tests | Vitest, Playwright |

The website's API types come from the Control API file. A wrong field name stops the build instead of failing in front of a user.

## Options not chosen

| Option | Why not |
| --- | --- |
| Go or Rust for the Gateway | Faster, but Python adds about 4 ms to calls that usually take seconds. It can be replaced later without changing the API |
| Next.js | Adds a third server; the admin website does not need search engines or server-made pages |
| LiteLLM as the engine | Saves time at the start, but one large dependency would see every key and prompt. Small adapters of our own are easier to check |
| Material UI, Ant Design or Mantine for the website | Complete and proven, but each brings its own look. shadcn/ui copies its parts into our repository, so we can change every detail |
| ECharts or Tremor for charts | ECharts suits very large data sets, which these pages do not have. Tremor adds a second set of components beside shadcn/ui |
| Kafka or RabbitMQ | One more system to run, far beyond what 5,000 requests a day needs |
| Kubernetes from day one | Too much upkeep for one developer; a managed container service is enough |
| Python 3.15 | Released in October 2026; 3.14 is more settled and supported until October 2030 |

## Code layout

One repository holds everything.

```text
services/gateway      Gateway API and provider adapters
services/control      Control API, Worker and Reporting
packages/shared       Settings, usage record and error codes used by both
web/admin             Admin website
api                   API files
database              Tables, changes and checks
infrastructure        Terraform, with one settings file for each region
```

## Test results

Tested on December 28, 2026, on a small two-processor computer, with a stand-in AI provider. The [experiment](../../experiments/stack_check.py) is not product code.

| Check | Result |
| --- | --- |
| Delay added by the Gateway | About 4 ms |
| Streaming | Parts arrive one by one |
| A full day of traffic, 5,000 requests, 100 at a time | No failures, done in about 35 seconds |
| Worker stops halfway | Every request saved exactly once |
| Fast store stops suddenly | No queued record lost |
| 200 calls sent together with a budget for 50 | Exactly 50 allowed |
| Database rules on PostgreSQL 18 | All 47 checks passed (100 after step 1.01) |
| Admin website | Builds, and refuses a wrong field name |

### Two problems found and solved

- **Dropped connections.** A few calls failed because the server and its caller both closed idle connections after 5 seconds. Rule: every server keeps idle connections longer than its callers do.
- **API type generator.** openapi-typescript 7.13 does not yet accept TypeScript 7. Rule: run it separately with TypeScript 5.9. Its output works with TypeScript 7.

### One setting to watch

The test saved every queue write to disk at once. Some managed services save once a second, so a crash could lose the last second. The Gateway therefore keeps its last minute of records and sends them again after a restart. Repeats are ignored.

## Versions in use

From step 1.02, the lock files `uv.lock` and `web/admin/pnpm-lock.yaml` hold the exact versions. Each one had been out for at least a week when it was chosen. The main ones on December 29, 2026:

| Python | Version | Website | Version |
| --- | --- | --- | --- |
| Python | 3.14.11 | Node.js | 24.24.0 |
| fastapi | 0.168.4 | react | 19.3.1 |
| uvicorn | 0.58.0 | vite | 8.4.5 |
| pydantic | 2.14.4 | typescript | 7.1.2 |
| psycopg | 3.3.10 | i18next | 27.2.16 |
| sqlalchemy | 2.1.10 | vitest | 5.1.2 |
| alembic | 1.20.1 | @playwright/test | 1.66.1 |
| cryptography | 51.0.1 | react-i18next | 18.0.4 |
| redis | 8.2.1 | @biomejs/biome | 2.6.11 |
| uv | 0.14.0 | pnpm | 12.30.1 |

Added in step 1.08, on December 30, 2026: joserfc 1.8.0 (BSD 3-Clause) to check Microsoft's tokens, httpx 0.29.0 to call Microsoft, and dnspython 2.9.2 (ISC) to look up the DNS record that proves a company domain.

Added in step 1.12, on December 31, 2026, for the website:

| Library | Version | License | Why |
| --- | --- | --- | --- |
| @tanstack/react-router | 1.172.1 | MIT | Pages and addresses, with typed links |
| @tanstack/react-query | 5.108.9 | MIT | Loads and caches what the API answers |
| openapi-fetch | 0.17.0 | MIT | Calls the API with the types made from the API file |
| @base-ui/react | 1.10.0 | MIT | Menus, dialogs and popovers that work with a keyboard and a screen reader |
| class-variance-authority, clsx, tailwind-merge | 0.7.1, 2.1.1, 3.7.3 | Apache 2.0, MIT, MIT | The small helpers shadcn/ui parts are written with |
| lucide-react | 1.96.0 | ISC | Icons |
| zod | 4.6.7 | MIT | Checks form values before they are sent |
| tailwindcss, @tailwindcss/vite, tw-animate-css | 4.3.5, 4.3.5, 1.5.0 | MIT | Styles |
| Hanken Grotesk, Red Hat Mono, IBM Plex Sans Arabic (Fontsource) | 5.3.1 | SIL Open Font License | The fonts from Screens, served by the product itself, so no page calls a font service |
| uqr | 0.1.3 | MIT | Added after 1.12: draws the QR code that adds the product to an authenticator app. Small, with no other packages, kept by UnJS. The code is drawn in the page itself, so the key never goes to another service |
| @axe-core/playwright | 4.14.1 | MPL 2.0 | Tests only: the accessibility check. MPL 2.0 asks that changes to its own files are shared; we use it unchanged |
| openapi-typescript | 7.13.0 | MIT | Makes `src/api/schema.d.ts` from the API file. It lives in its own small package, `web/admin/tools/api-types`, with TypeScript 5.9, because it does not accept TypeScript 7 yet |

The shadcn/ui parts are written into `web/admin/src/components/ui` in shadcn's form, with its settings in `components.json`. They are ours to change, as shadcn/ui intends.

Images: PostgreSQL 18.7, Valkey 9.2.2, Mailpit 1.35.1, Python 3.14.11 slim and nginx 1.31.11 Alpine, each pinned to its exact digest.

psycopg uses the LGPL 3.0 license. That is fine here, because the product uses the library without changing it. The accessibility check, used in tests only, uses MPL 2.0 and the fonts use the SIL Open Font License. Every other library uses MIT, BSD, ISC or Apache 2.0. ISC says the same as MIT in fewer words.

## Versions tested

The stack check of December 28, 2026 used these:

| Python | Version | Website | Version |
| --- | --- | --- | --- |
| fastapi | 0.169.1 | react | 19.3.1 |
| uvicorn | 0.58.0 | vite | 8.4.6 |
| pydantic | 2.14.4 | typescript | 7.1.2 |
| httpx | 0.29.0 | @tanstack/react-router | 1.172.1 |
| psycopg | 3.3.11 | @tanstack/react-query | 5.109.0 |
| sqlalchemy | 2.1.10 | openapi-fetch | 0.17.0 |
| alembic | 1.20.1 | tailwindcss | 4.3.5 |
| redis | 8.2.1 | recharts | 3.11.3 |
| authlib | 1.10.0 | zod | 4.6.7 |
| argon2-cffi | 25.1.0 | vitest | 5.1.2 |

shadcn/ui was chosen after this test. Step 1.12 tried it with the other pieces, on Base UI.

Releases use a lock file with exact versions. Updates are proposed automatically and merged only after the tests pass.

## Still to decide

- **Cloud for the UAE:** Azure is the working plan, because [Amazon's UAE region is damaged](providers.md#amazons-uae-region-is-not-usable-now). Nothing in this stack depends on it.
- **Managed Redis in the UAE:** confirm that Azure Managed Redis is offered in UAE North. If not, we run Valkey ourselves.

## Sources

- [Python version support](https://devguide.python.org/versions/)
- [PostgreSQL versions on Azure](https://learn.microsoft.com/azure/postgresql/flexible-server/concepts-supported-versions)
- [Azure Cache for Redis is being retired; Azure Managed Redis replaces it](https://learn.microsoft.com/azure/azure-cache-for-redis/retirement-faq)
