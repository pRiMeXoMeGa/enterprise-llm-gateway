# Feature specification

What each page and module contains. See the [feature list](feature-list.md) for numbers and releases, and [extended features](extended-features.md) for features 33 to 47.

## Workspace features

These pages are where developers find models, test them and learn the API.

### Shared shell and home page

- **Includes:** environment badge, collapsible sidebar, breadcrumbs, screen search (Cmd+K), automatic timezone, notification bell, user menu, sign out
- **Home page:** counts of providers, subscriptions, accounts and priced models; 11 quick actions; latest credential, pricing and capability backups
- **Needs:** menus filtered by role and blocked on the server too; a notification service; scheduled backups that never hold secrets in plain text
- **Enterprise additions:** organization and project switcher, spend against budget, active incidents, restore with preview and approval

### Explorer and Models

- **Includes:** routing by category, provider, subscription and account; account deployments, live models and account details; live model fetch; filters by type and pricing; region scoping
- **Needs:** one adapter per provider, cached discovery results, a secret reference and health state for each account
- **Enterprise additions:** connection test, model lifecycle (preview, approved, deprecated, blocked), retirement alerts, approved-model lists per project, aliases such as `chat-default`

### Chat Playground

- **Conversations:** create, rename, pin, delete
- **Input:** images, audio, documents, pasted images, streaming switch
- **Controls:** temperature, top-p, max tokens, number of choices, seed, reasoning effort and token budget
- **Advanced:** prompt caching, multimodal, penalties and logprobs, tools, response format, stop sequences, fallback, extra body
- **Needs:** settings checked against each model's capabilities before sending
- **Enterprise additions:** side-by-side model comparison, copy as code, saved prompt versions, cost and trace ID per reply, an approved list for extra body fields

### Embeddings Playground

- **Includes:** single, batch, tokenised and image inputs; region prefix; provider-specific settings; a rule for unsupported media; fallback with its own full route; results panel
- **Enterprise additions:** a block on falling back to a model with a different vector space, because mixed vectors corrupt a search index

### Pricing and Model Capabilities

- **Pricing:** input, output, cached and hourly prices; filters; cost calculator
- **Capabilities:** context size, maximum output, supported media, tools, reasoning levels
- **Needs:** price history with effective dates, so old requests keep their original cost
- **Enterprise additions:** cache-write, reasoning, audio and image prices; contract discounts; a rule that blocks any model without a price

### Docs and SDK

- **Docs site:** API Guide, SDK Guide and Release Notes tabs; version number; Live badge; in-page search; light and dark theme; open in new tab; wrapper and SDK downloads
- **API guide:** environments, JWT authentication, request envelope and tracking, attribution fields, quickstart, streaming, fallback, tools, multimodal, reasoning
- **API behaviour:** one OpenAI-style request shape; the gateway authenticates, finds credentials, checks capabilities, translates, calls the model, then returns the answer with cost, usage and warnings
- **Python SDK:** a native client, async calls, client configuration, per-call overrides, and wrappers for LangChain, AutoGen 0.4+, pyautogen 0.2.x and CrewAI
- **Needs:** a versioned base path, plus SDK releases separate from the gateway but tested against it
- **Enterprise additions:** TypeScript SDK, OpenAPI file, runnable examples that use the reader's own key, changelog alerts, deprecation policy

## Monitoring features

Almost all 24 monitoring pages use the same filter bar, so we should build that bar once and reuse it everywhere.

### Shared controls

- **Scope:** My Usage or All Traffic, with a chip showing whose data is on screen
- **Time:** 1 hour, 6 hours, 24 hours, 7, 30 and 90 days, or a custom range
- **Filters (vary by page):** provider, service, model, platform, project, module, sub-module, process, API, work scope, agent, work item, run ID, gateway environment, caller environment, subscription, organization
- **Status:** success, failed, partial; a switch to exclude documentation traffic
- **Refresh:** manual button, automatic refresh every 30 seconds on Overview and Live Health, last-updated time
- **Export:** CSV on individual charts and tables, and PDF on the cost chart
- **Needs:** the server enforces scope, so a developer cannot reach All Traffic by changing a link
- **Enterprise additions:** saved views, shareable links, scheduled reports, alerts created from any chart

### Traffic and reliability pages

| Page | Core content | Enterprise additions |
| --- | --- | --- |
| Overview | Requests, success rate, failures, tokens, cost and average latency against the previous period; cost by type; request volume; top providers, operations, models, projects and subscriptions; trace lookup by run ID | Budget used, p95 latency, service targets, open incidents |
| Trends | 15-minute or 1-hour intervals; status mix; tokens against cost; split by any dimension (top 8); success rate; errors; total, model and first-token latency | Week-on-week comparison, deployment markers |
| Requests | Search by run ID, trace button, volume, status mix, requests by hour; a log with time, request ID, attempt number, primary or fallback stage, status, model, user and process; open a row to see every attempt | One row per request with attempts nested inside, full-text search, replay in the playground, controlled access to prompts and replies |
| Live Health | System status, requests, error rate, average latency and fallback rate for the last 5 minutes; health by provider; adjustable window; 30-second refresh | Test calls when traffic is quiet, circuit state, provider status feeds, a public status page |
| Latency | Average, p50, p90, p95, p99, minimum and maximum for total time, model time, first chunk and credential fetch; distribution; trend; time per pipeline stage for each provider | Targets by model, gateway overhead as its own figure, slowest requests list |
| Streaming | Streams, completion rate, failed streams, first-chunk time, chunks per stream; trend; comparison by provider; failures by stage | Tokens per second, client disconnects, breaks after the first token |
| Fallback | Triggers, success rate, time lost, added latency; top failing and rescuing providers; common errors; where the fallback setting came from | Cost of fallback, alert when one route keeps failing |
| Errors | Totals, status codes, types; trend; concentration by project, module or process; 30-day calendar; top messages; recent errors with run ID | Grouping by cause, full paging, whether fallback rescued the request, owner, suggested fix |
| HTTP Status | Count by status code, success against error over time, 4xx against 5xx, table with error rates | Gateway and provider codes side by side |
| Regions | World map sized by volume and coloured by error rate, table by provider and region | Data residency check, blocked-region alerts |

### Cost and ownership pages

| Page | Core content | Enterprise additions |
| --- | --- | --- |
| Cost & Tokens | Grouping by 14 dimensions; daily and cumulative cost; 30-day forecast; cost by provider; cost split into eight types; detailed table; notice when prices are missing | Budget line on the chart, invoice matching, currency choice |
| Cost Dimensions | Input and output share; trend; pricing tiers such as long context; changes made before sending; cache hit rate, write rate and cached share; requested against actual reasoning effort | Money saved by caching, cost of each automatic change |
| Projects | Platform, project, module, sub-module, process, then individual requests; share, success, tokens, cost per request, duration and fallback rate; daily volume and spend | Owner, budget, cost centre, month-end statement |
| Processes | Number of processes, share of the top three, biggest spender; concentration curve; cost ranking; full table | Alert when one process jumps in cost, cheaper model suggestions |
| Users | Personal requests, tokens and cost in My Usage | Comparison by team, inactive users, personal limits |
| Subscriptions | Ranking, daily volume of the top six, cost by type, active users; organizations and accounts on each subscription | Provider quota used, renewal date |
| Organizations | Ranking, top accounts, active users and projects; subscriptions and accounts used | Budget, limits and contract terms for each organization |

### Usage and comparison pages

| Page | Core content | Enterprise additions |
| --- | --- | --- |
| Providers | Success rate against a 95% target; cost share; requests, latency, tokens and cost by type; link from provider to its models | Rate-limit hits, circuit state, outage history |
| Models | Ranking with a sort choice; cost against volume bubble chart; detailed table | Cost per successful request, retirement date, cheaper alternatives |
| Compare Providers | Two providers side by side with a winner for each measure; seven-day volume; a table that crosses any two dimensions | Quality scores, minimum sample size, comparison by model |
| Activity | Requests by weekday and hour, peak hour, daily calendar for 30, 60 or 90 days | Capacity planning, unusual-hours alert |
| Feature Adoption | Daily share and totals for images, audio, documents, tools, streaming, reasoning and caching | Adoption by team, unused paid features |
| Response Quality | Total responses, tool-call rate, reply length, finish reasons | User ratings, automated scoring, refusals, format failures, groundedness |
| Complexity Impact | Latency, cost and tokens by number of messages in the chat | Grouping by input size and tool use as well |

## Attribution: the tags on every request

Every request should carry a small tracking envelope, because cost, error and usage reports can only be split by what was recorded at the time. A missing tag cannot be rebuilt later.

![Request tags: ownership and cause](../diagrams/request-tags.svg)

One run can cross several processes, so the two sets must be stored separately rather than forced into one tree.

### Rules for each tag

| Tag | Rule |
| --- | --- |
| Gateway environment | Stamped by the gateway, so callers cannot omit or fake it |
| Run ID | Created automatically when missing |
| Platform | Required |
| API operation | Required for production traffic |
| Work item | Optional; useful when tracking documents |
| Agent | Required only for agent traffic |
| Work scope | Optional; friendly names, not raw IDs |
| Sub-module | Optional |

User and organization should come from the sign-in or key, never from the caller's own text.

### Attribution pages

| Page | Core content | Enterprise additions |
| --- | --- | --- |
| API Operations | Operations ranked by spend; biggest spender; most expensive call; tables of work scopes and work items; drill-down | Price per business outcome, target cost for each operation |
| Runs | Number of runs; median, p95 and maximum calls, tokens and cost for each run; most expensive runs with calls, failures and duration | Cost and call limits for each run, loop detection, step-by-step timeline |
| Agents | Agents ranked by spend; a detail page with requests, cost, latency, models, fallback and cache rate, plus the operations and processes it touches | Agent owner, approved tools, budget, kill switch |
| Attribution Coverage | Share of requests carrying each tag; callers sending no tags with cost and last seen; documentation traffic; a plan to make platform mandatory at 100% coverage | Coverage by spend, automatic reminders to owners |

- Add cost centre as a tag, so finance can charge teams back.
- Keep a registry of allowed names, so spelling differences do not split a report.
- Warn on missing tags in development, then reject them in production.

## Admin features

Eight pages cover setup and oversight. User and role management has its own pages, described in [Identity and access](identity-and-access.md).

| Page | Core content | Enterprise additions |
| --- | --- | --- |
| Credentials | Provider, subscription, account and model tree; tree or table view; search; default subscription; direct API or cloud platform label; add provider, import, export, backups | Masked secrets, rotation dates, owner, connection test, second approval, exports that never contain secrets |
| Pricing | Token and hourly prices; add, import, export, backups; sync from an upstream source; row menu | Effective dates, contract discounts, approval before a sync changes prices |
| Capabilities | Context, maximum output and reasoning type; add, import, export, backups; upstream sync | Coverage for every provider, test results that prove each capability |
| Ops | Reload credentials, settings, prices and capabilities without a restart; read-only validators for missing fields and orphans; summary-job health; cache statistics; backups taken before each write | Confirmation and audit entry for each action, rollout to every instance, alerts on stale jobs |
| Audit Log | Time, audit ID, operation, resource, path, administrator and status; filters by administrator, operation and type; CSV | Before and after values, reason, IP address, sign-in events, tamper evidence, security-tool export |
| Traffic & Anomalies | Volume spikes by statistical threshold, users at 3 times their normal level, providers whose error rate rises 5% or more; adjustable threshold | Notifications, automatic limits, incident record |
| User Activity | Users active in 7 days, 7 to 30 days or longer ago; search; providers and models used; 30-day cost | Invite, suspend, change role, end sessions, access review |
| Cost Governance | Month-to-date spend, month-end projection, budget and percentage used; grouping by organization, subscription or project; top spenders | Budgets saved on the server, alerts, approval, blocking |

Providers to support first: OpenAI, Anthropic (Claude), Azure, AWS Bedrock, AWS SageMaker, and open models we host with vLLM or Ollama. Google Gemini and Groq follow. See [Providers](architecture/providers.md).
