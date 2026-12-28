# Feature list

The product has 47 features across three releases. The numbers are permanent references, so they do not run in order within each table. Ideas that are not yet approved are in [Feature enhancements](feature-enhancements.md).

## Release 1: core product

| No. | Feature | What it includes |
| --- | --- | --- |
| 1 | Sign-in | Microsoft company sign-in, or email and password with a sign-up page |
| 2 | Sessions and account security | Refresh tokens, password reset, two-step verification, device list |
| 3 | Organizations, projects and teams | Separate data for each customer; teams with their own budgets and reports |
| 4 | User management and roles | Invitations, nine roles plus a prompt reader role, suspension, access reviews |
| 5 | Audit log | Reads, writes, sign-ins, before and after values |
| 6 | Credential vault | Provider secrets, rotation, masked display, connection test |
| 7 | Model catalog | Live discovery, approval, retirement of old models |
| 8 | Pricing and capabilities | Versioned prices, model limits, cost calculator |
| 9 | One API | Chat and embeddings, with streaming |
| 10 | Reliable delivery | Checks before sending, retries, circuit breakers, fallback |
| 11 | API keys and limits | Limited keys, service accounts, request and token limits |
| 12 | Request tags | Platform, project, operation, run and other tags |
| 13 | Budgets | For organizations, projects, teams, people and keys, with alerts and blocking |
| 14 | Main dashboards | Overview, Requests, Errors, Latency, Fallback, Cost & Tokens, Projects, Attribution Coverage |
| 15 | Live health and alerts | Test calls, provider status, notifications |
| 16 | Playgrounds | Chat, with two models side by side, and embeddings |
| 17 | Developer documentation | API guide, Python SDK, release notes |
| 18 | Backups and checks | Snapshots, settings validators, approved restore |
| 33 | Load balancing | Traffic shared across accounts and regions |
| 34 | Emergency stop | Instant block on a model, key, user, project or provider |
| 35 | Access requests | Request and approve models, keys, limits and budgets |
| 47 | Regional deployment | A full, separate copy in each region, UAE first |

## Release 2: enterprise depth

| No. | Feature | What it includes |
| --- | --- | --- |
| 19 | Company identity | Automatic user removal (SCIM), passkeys, enforced Microsoft sign-in |
| 20 | Guardrails | Personal data, secrets, prompt injection, content checks |
| 21 | Response caching | Exact match first, then similar meaning |
| 22 | Routing rules and aliases | Conditions, weights, names that hide the real model |
| 23 | Detailed cost tracking | Cost by run, agent, operation and process |
| 24 | Remaining dashboards | All other monitoring pages and anomaly alerts |
| 25 | Chargeback | Monthly statements and invoice matching |
| 26 | Enterprise operations | Security-tool export, retention, private networking |
| 27 | More SDKs | TypeScript, LangChain, AutoGen, CrewAI |
| 36 | Prompt library | Versions, approval, rollback |
| 37 | Batch jobs and priority queues | Delayed work at lower priority |
| 38 | More AI types | Images, speech, live voice, document reranking |
| 39 | Safe model changes | Test, compare, switch, roll back |
| 40 | Settings as code | Reviewed changes, promotion, Terraform |
| 41 | Model retirement assistant | Early warning, affected projects, tested replacement |
| 43 | Privacy-based routing | Sensitive requests kept in approved places |
| 44 | Runaway agent protection | Limits on calls, cost, time and repetition |

## Release 3: advanced

| No. | Feature | What it includes |
| --- | --- | --- |
| 28 | Agent and MCP gateway | Approved tools, tool permissions, tool-call records |
| 29 | Quality scoring | User ratings, automated scoring, quality-based routing |
| 30 | Cost forecasting | Month-end and 30-day projections |
| 31 | Customer-managed encryption keys | Each customer controls its own key |
| 32 | Compliance evidence packs | Ready-made exports for audits |
| 42 | AI coding tool control | Coding assistants under company budgets and logs |
| 45 | Savings advisor | Cheaper options with proof of quality |
| 46 | Ask your data | Plain-language questions about usage and cost |
