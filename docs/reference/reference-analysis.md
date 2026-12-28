# Reference system analysis

> Private. This describes problems and usage figures from an existing system. Do not publish it.

## Summary

We are building one secure front door for every AI model a company uses: a single API, two ways to sign in, and full control over access, cost and reliability. This spec combines 112 reference screenshots with the research report on enterprise gateways.

- **Coverage:** all 44 menu pages have been seen: 8 Workspace, 24 Monitoring, 4 Attribution and 8 Admin. The sign-in page and most add and edit forms have not. The product itself has 46 planned features, and numbers 33 to 46 are our own additions.
- **Worth matching:** cost per user action, tags on every request, a check on who leaves tags out, spend concentration, and validation tools for administrators.
- **Worst reporting fault:** the reference counts each attempt as a request. It shows 81.0% success, although every failed attempt in the figures has a matching successful fallback.
- **Biggest cost gap:** about 89% of spend carries no platform or operation tag, and budgets are saved only in the administrator's browser.
- **Biggest security gaps:** roles are not yet shown for users, the audit log displays only read actions, and one account appears to serve both administration and application traffic.
- **Not seen:** sign-in, sign-up, user management, API keys, rate limits, guardrails and alert settings.

All usage figures come from one account's My Usage view over about 24 hours. The All Traffic view was never captured.

## How well the reference is tagged

| Tag | Requests carrying it | Rule for our build |
| --- | --- | --- |
| Gateway environment | 100% | Stamped by the gateway, so callers cannot omit or fake it |
| Run ID | 96.88% | Create one automatically when missing |
| Platform | 50.67% | Required |
| API operation | 48.99% | Required for production traffic |
| Work item | 47.55% | Optional; useful when tracking documents |
| Agent | 46.96% | Required only for agent traffic |
| Work scope | 10.54% | Optional; friendly names, not raw IDs |
| Sub-module | 2.02% | Optional |

User and organization should come from the sign-in or key, never from the caller's own text. The other environment tag, supplied by the caller, was partly off screen.

## What the Ops page shows about the design

- **Two services:** one gateway for requests and a separate monitoring service. This is worth matching, because a slow report cannot then delay a model call.
- **Settings in a key vault, held in memory:** credentials, prices, capabilities, role lists and the token issuer are loaded from the vault. We should keep only secrets there, and put prices and capabilities in a versioned database.
- **Prepared summaries:** hourly and daily jobs build the report data, with separate jobs that repair gaps.
- **Cache on one instance:** cache counters live in one instance's memory and reset on restart. Shared caching would give consistent figures across instances.

## Reporting problems to avoid

The reference has 26 problems that would mislead an operator or weaken control. **Confirmed** means the figures or on-screen text prove it; **Likely** means it is our inference, not checked in code.

### Counting requests and errors

| What the screens show | Cause | Rule for our build |
| --- | --- | --- |
| 1,203 requests and 81.0% success | Confirmed: the log lists a failed first attempt and its successful fallback under one request ID, and counts both. The real figure is 975 requests | Report the result the user received, and attempts separately |
| 228 failed streams, but 456 failures by stage; the Errors page also showed exactly double | Confirmed: failures are counted twice | One error record per attempt, with a unique ID |
| HTTP Status shows about 100 errors and almost no success in the busiest hour, which had 104 attempts | Confirmed: success is calculated by subtracting the doubled errors | Count successes directly |
| Fallback On looks worse than Fallback Off | Likely: the same counting rule | Show the share of failures rescued |
| One retired model was called 228 times and failed every time | Confirmed: the provider reports the model as withdrawn, and the gateway keeps trying it | Mark it retired after the first such error, skip it, and alert the owner |
| The provider says 404, HTTP Status says 500, and the Errors page shows no code | Confirmed: the original code is lost | Store the provider code and gateway code as separate fields |
| Every error has the type RuntimeError, messages are cut at 80 characters, and only the latest 50 are analysed | Confirmed on the Errors page | Clear error types, grouping by cause, and counts over the full period |

### Time and latency

| What the screens show | Cause | Rule for our build |
| --- | --- | --- |
| Charts labelled Calcutta match the Activity page hour for hour, but Activity is labelled UTC | Confirmed: UTC times carry a local label, 5.5 hours out | Store UTC, convert once on display, and test it |
| Requests says updated 07:46 UTC when the time was about 13:14 UTC | Confirmed: some times are shifted 5.5 hours the wrong way | The same single conversion rule |
| Hours with no traffic vanish from time axes | Confirmed | Fill empty intervals with zero |
| Latency bands labelled p75 and p95 reach 35.7 s and 89.1 s, which the table lists as p90 and p99 | Confirmed: wrong labels, and p25 is stated to be an estimate | Plot true percentiles only |
| Complexity Impact shows p25 to p95 calculated from the average | Confirmed by the page's own note | Show no percentile until it is measured |
| First-chunk time by provider repeats the model time: 1.131 s on both pages for one provider | Confirmed: the chart shows total model time under a first-chunk label | Measure the first chunk itself |
| Model time for one provider (1.213 s) is longer than total time (1.098 s) | Likely: failed calls are missing from one average | Use the same requests for every stage |

### Cost and usage

| What the screens show | Cause | Rule for our build |
| --- | --- | --- |
| One platform has a 100% share, but only $2.57 of $24.20 | Confirmed: untagged spend is left out | Always show an Unattributed row |
| Platform coverage reads 50.67% | Confirmed: it counts requests. By spend, coverage is about 11% | Show both, and base enforcement on spend |
| The 30-day forecast falls to $0 within a week | Confirmed: a straight line through two days of data | Hide the forecast until there are 14 full days |
| Reasoning was requested on 1,058 attempts, but only 384 tokens and $0.00 were recorded | Likely: reasoning use is not read from every provider | Test usage capture for each provider |
| 76.2% of requests were changed before sending, about 2,100 changes, with only 228 explained | Confirmed: the other counters read zero | Name every change and return it as a warning |

### Health and quality

| What the screens show | Cause | Rule for our build |
| --- | --- | --- |
| System is HEALTHY with 0 requests, 0.0% errors and 0.00 s latency | Confirmed: no data is treated as good data | Show No data, and run test calls |
| A provider with no traffic wins on latency and cost; the other wins on success with 30.9% | Confirmed: blanks are treated as zero | Require a minimum sample and a minimum success rate |
| Response Quality shows 9530% streaming and 70% reasoning; Feature Adoption shows 95.3% and 0.7% | Confirmed: percentages are multiplied by 100 twice | One shared calculation with range tests |
| About 595 successful responses have no finish reason | Likely: one provider's adapter does not record it | Require it from every adapter |
| Regions is empty, and records without a region are hidden | Confirmed by the page's own note | Record the region on every attempt, and count the missing ones |

### Administration

| What the screens show | Cause | Rule for our build |
| --- | --- | --- |
| The Audit Log promises write operations, but all 69 entries are reads | Confirmed for this period; no write was available to check | Log reads and writes, filter to writes by default |
| Cost Governance says On track with no budget set | Confirmed | Show No budget set |

### Smaller points

- Totals drift from 1,203 to 1,186 between pages. This is not an error: the 24-hour window moved while the photos were taken. Add a fixed as-of time so pages can be compared.
- Input cost ($6.20) already includes cache reads and writes, so they must not be added again.
- Home shows 14 priced models while Pricing shows 279. The two need one definition.
- Capabilities cover 5 of the 7 providers, so checks before sending may be incomplete for two.
- The hourly repair job last ran 6 days ago with no warning on screen. This may be normal, but the page should say so.
- There are no credential backups, against two for prices and three for capabilities.
- Some pages show developer notes, such as internal endpoint names and backlog comments. Users should never see these.

## Enterprise gaps to close

The reference is strong on reporting and weak on control. It can show overspending or misuse, but nothing captured shows it stopping either.

| Gap | Evidence | What we build |
| --- | --- | --- |
| Budgets that hold | Stated on screen: budgets are stored in the browser, and a server version is still on the backlog | Server budgets with alerts, approval and blocking |
| User and role management | Stated on screen: the user list comes from usage logs, and roles are not filled in yet | Invitations, roles, suspension, access reviews |
| Separate human and machine accounts | The administrator in the audit log has the same user name as the account sending application traffic | Personal sign-in for people, service accounts for applications |
| Alerts | An active error surge is shown, with no alert settings visible | Rules sent to email, Teams, Slack or an on-call tool |
| API keys and rate limits | No page or menu item | Limited keys, request and token limits |
| Guardrails and data protection | No page or menu item | Personal data, secrets, prompt-injection and content checks |
| Prompt logging and retention | No setting seen | Logging level and retention for each project |
| Real quality measurement | Response Quality covers only finish reasons, length and tool calls | User ratings and automated scoring |
| Data residency | Region is not recorded | Region rules enforced before each call |

## Screens still to capture

Every menu page has been seen. These remaining screens would settle open design questions, but none of them blocks the first release.

- [ ] Sign-in page, user menu and notification panel
- [ ] One request opened from the Requests page, showing its attempts
- [ ] One run opened from the Runs page
- [ ] The add and edit forms for credentials, prices and capabilities, with secrets hidden
- [ ] Users and Cost Governance in the All Traffic view after loading
- [ ] The Error surges tab in Traffic & Anomalies
- [ ] The Pricing calculator and the API guide's request envelope page
