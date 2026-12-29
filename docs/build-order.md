# Build order

Build identity, request tagging and correct counting first, because access, cost and every dashboard depend on them. Numbers in brackets refer to the feature list.

This page is the overview. The [build plan](build-plan/README.md) has the detailed steps, and its order is the one to follow.

## Ready to use

The finished repository must work for anyone who forks it. Nothing outside it is needed to start, and every outside service is a setting that can be added later.

| Part | Works from the start | Can be added later |
| --- | --- | --- |
| AI models | A built-in test model with made-up answers | OpenAI, Claude, Azure, Amazon, or models hosted by the user |
| Email | A local mailbox that shows every message | Any email service |
| Web address | The user's own computer | Any domain |
| Sign-in | Email and password | Microsoft company sign-in |
| Provider secrets | An encrypted store on the same computer | A cloud key vault |
| Region | Set to the UAE | EU, India or US |
| Place to run | Containers, started with one command | Any cloud |

The test model, local mailbox and local secret store are for trying the product. The start page must warn when any of them is still in use, so nobody mistakes a trial for a real setup.

## First release

1. One region-locked copy for the UAE, with organizations, projects, teams and data isolation (47, 3)
2. Sign-in, sessions and refresh tokens (1, 2)
3. User management, roles and audit log (4, 5)
4. Credential vault, model catalog and model retirement (6, 7)
5. Versioned prices, capabilities and cost calculator (8)
6. Request tags, with platform, project and operation required in production (12)
7. Chat and embeddings API with checks, retries, breakers, fallback and load balancing (9, 10, 33)
8. API keys, service accounts, rate limits and emergency stop (11, 34)
9. Usage records that separate requests from attempts, needed by budgets and dashboards
10. Server budgets and access requests (13, 35)
11. Main dashboards with one shared filter bar (14)
12. Live health and alerts (15)
13. Chat and embeddings playgrounds (16)
14. API guide, Python SDK and release notes (17)
15. Backups, validators and approved restore (18)

## Second release

1. Company identity: SCIM, passkeys and enforced Microsoft sign-in (19)
2. Guardrails (20)
3. Detailed cost tracking, then runaway agent protection (23, 44)
4. Remaining dashboards and anomaly alerts (24)
5. Routing rules and aliases, then safe model changes and the retirement assistant (22, 39, 41)
6. Security-tool export, retention and private networking, then privacy-based routing (26, 43)
7. Prompt library (36)
8. Settings as code (40)
9. Response caching (21)
10. Batch jobs and priority queues (37)
11. More AI types (38)
12. Chargeback and invoice matching (25)
13. TypeScript SDK and framework wrappers (27)

## Third release

1. Quality scoring and quality-based routing (29)
2. Agent and MCP gateway (28)
3. Cost forecasting, then the savings advisor (30, 45)
4. AI coding tool control (42)
5. Ask your data (46)
6. Customer-managed encryption keys (31)
7. Compliance evidence packs (32)

## Tests that must pass before launch

- [ ] A fresh fork starts with one command and answers a chat request, without any outside account
- [ ] Adding a provider, email service or web address needs only settings, no change to the code
- [ ] One failed attempt followed by a successful fallback counts as one successful request and two attempts
- [ ] Request totals match on every page for the same fixed period
- [ ] Tagged plus unattributed spend equals total spend
- [ ] Every percentage stays between 0 and 100
- [ ] The same event shows the same local time on every page
- [ ] A page with no traffic says No data
- [ ] A budget set on one computer applies on another, and stops spending at its limit
- [ ] One provider account reaching its limit causes no failed user requests while another has capacity
- [ ] An emergency stop blocks new requests on every gateway instance within 10 seconds
- [ ] Nobody can approve their own access request
- [ ] No request, record, backup or email leaves the region
- [ ] One customer cannot see or change anything of another customer, on any page or address
- [ ] A team budget stops the team at its limit while the rest of the project continues
- [ ] Team totals plus "No team" equal the project total
- [ ] Every page works from right to left
