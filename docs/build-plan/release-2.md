# Release 2: enterprise depth

29 steps. Start after version 1.0 is in use, because real use will change some priorities. Read [How to use this plan](README.md) first.

The pages of this release are not drawn yet. Step 2.01 draws them, and the owner approves them before any page is built. Table and operation names below are proposals until then.

| Part | Steps | What it adds |
| --- | --- | --- |
| A. Design | 2.01 | Tables, operations and pages for this release |
| B. Identity and safety | 2.02 to 2.05 | Automatic user removal, passkeys, guardrails |
| C. Cost and insight | 2.06 to 2.11 | Cost by run and agent, agent limits, all other dashboards |
| D. Prompts, models and routing | 2.12 to 2.15 | Prompt library, routing rules, safe model changes, retirement assistant |
| E. Data and operations | 2.16 to 2.18 | Exports, private networking, privacy routing, settings as code |
| F. Speed and more AI types | 2.19 to 2.25 | Caching, batch jobs, more providers, speech, images, live voice |
| G. Finance, developers, finish | 2.26 to 2.29 | Chargeback, more libraries, version 2.0 |

## Part A. Design

### 2.01 Design release 2

**Features:** 19 to 27, 36 to 41, 43, 44 · **Size:** Large · **Needs:** 1.36

**Build**

- Compare the plan with what users of version 1.0 asked for. Propose a changed order to the owner if needed.
- Add the new tables, rules and operations to the design files, with the same checks as in step 1.01.
- Draw the new pages in the look of [Screens](../screens.md), on computer and phone, and have the owner approve them.
- Check the current documents of every provider and standard used below, because they change often.

**Done when:** the owner has approved tables, operations and pages.

## Part B. Identity and safety

### 2.02 Automatic user removal (SCIM)

**Features:** 19 · **Size:** Medium · **Needs:** 2.01

**Build**

- SCIM 2.0 for people and groups, one token for each organization, tested with Microsoft Entra first.
- Groups give roles and teams. A person removed at the company loses sessions, keys and access at once. Usage stays.
- A page with the last changes and errors. A dry run before the first real run.

**New tables:** SCIM connections, SCIM changes

**Tests**

- A large first import, a repeated import and a broken import leave the right people.
- The last administrator can never be removed automatically.

**Done when:** removing a person in a stand-in directory stops that person's next call within a minute.

### 2.03 Passkeys and required Microsoft sign-in

**Features:** 19 · **Size:** Medium · **Needs:** 2.02

**Build**

- Passkeys as a second step and as the only step. Several for each person, with names and removal.
- An organization can require Microsoft sign-in for its own domains. Emergency accounts are excluded and always give an alert.
- A preview shows who would be locked out before the rule starts.

**Tables:** `identity.second_factors` (kind passkey), `tenancy.organization_domains` (required Microsoft)

**Tests**

- Browser tests with a virtual passkey device.
- Email and password are refused for a required domain, with a helpful text.

**Done when:** an organization can switch off passwords for its staff without locking anyone out by mistake.

### 2.04 Guardrail engine and policies

**Features:** 20 · **Size:** Large · **Needs:** 2.01

**Build**

- Checks before and after the model, in a fixed order, with a time limit for each. Decide for each check what happens when it fails: allow or refuse.
- Actions: record, warn, hide the value, block.
- Policies for the organization, with stricter ones for projects. A project can never make a policy weaker.
- Test page: paste a text and see what would happen. A trial mode that only records.
- For streams: check in small parts before sending them on, and say in the guide how much delay this adds.
- Results are saved without the found value itself. Error type `guardrail_block`.
- An interface for outside check services, which must follow the region rule.

**New tables:** guardrail policies, policy versions, findings

**Tests**

- Every action, before and after the model, normal and streaming.
- Added time under 50 ms for 95% of calls with the built-in checks.

**Done when:** a policy can be tried in trial mode on real traffic, then switched to blocking.

### 2.05 Guardrail checks

**Features:** 20 · **Size:** Large · **Needs:** 2.04

**Build**

- **Personal data:** names, addresses, phone numbers, bank and card numbers, Emirates ID, passports, in English and Arabic. Values can be replaced before the call and put back in the reply.
- **Secrets:** keys, tokens and passwords of common services.
- **Hidden instructions:** in prompts, documents and tool results.
- **Harmful content:** by category and level, for requests and replies.
- **Own rules:** word lists and patterns, with a time limit for each pattern.
- All checks run inside the region. Models used for checks are listed with their license.

**Tests**

- A fixed set of made-up examples for each check and language, with the share found and the share of false alarms shown in the documents.
- Known tricks: spaces inside numbers, other alphabets, encoded text.

**Done when:** the measured results are in the documents, and the owner has accepted them.

## Part C. Cost and insight

### 2.06 Cost by run, agent, operation and process

**Features:** 23 · **Size:** Large · **Needs:** 2.01

**Build**

- Pages: API Operations, Runs, Agents and Processes, as described in the [specification](../feature-specification.md#attribution-pages).
- Step-by-step timeline of a run. Cost of each automatic change. Money saved by the provider's cache.
- Register of agents with owner, purpose and state. A price for one business result, such as one contract reviewed.
- Summary tables in 15-minute steps, only if a page takes more than two seconds.

**New tables:** agents, business results, summaries if needed

**Tests**

- Cost by operation, by agent and by process each add up to the same total.

**Done when:** a finance person can answer "what did this agent cost last month, and why" from one page.

### 2.07 Runaway agent protection

**Features:** 44 · **Size:** Medium · **Needs:** 2.06

**Build**

- Limits for each run: calls, tokens, cost, time and depth of agents calling agents. Checked in the same script as budgets.
- Find nearly equal requests repeated within a run.
- Actions: warn, slow down, wait for a person, stop. The owner gets the reason and the list of calls.
- Suggest limits for each agent from its normal use. Requests without a run ID use the key's limits.

**New tables:** run limits, runs

**Tests**

- A looping test agent stops at its limit. A busy but healthy agent does not.

**Done when:** the loop test stops with a clear message to its owner.

### 2.08 More dashboards: traffic

**Features:** 24 · **Size:** Medium · **Needs:** 2.01

**Build**

- **Trends:** any number split by any group, with week-on-week and markers for releases.
- **Streaming:** completion, first part, tokens a second, callers who left, breaks after the first token.
- **HTTP Status:** gateway and provider codes side by side.
- **Regions:** table and map by processing location, with a check that all are allowed.
- **Latency targets** for each model, and a list of the slowest requests.

**Tests**

- Failed streams are counted once. Success is counted directly, never by subtraction.

**Done when:** every number comes from the shared formula module, and new formulas are in [Dashboard formulas](../dashboard-formulas.md).

### 2.09 More dashboards: cost and ownership

**Features:** 24 · **Size:** Medium · **Needs:** 2.06

**Build**

- **Cost Dimensions:** input and output, long-context steps, cache rates, requested and actual reasoning.
- **Users:** own use, and comparison by team for those who may see it.
- **Subscriptions:** cost, active users, provider quota used, renewal date.
- **Organizations:** for platform owners, totals only.
- **User Activity:** who was active when, with links to suspend, remove or start a check.
- **Cost Governance:** month so far, budget and top spenders in one view.

**Tests**

- A platform owner sees totals but can never open a request.

**Done when:** each page follows the role table, also when the address is typed by hand.

### 2.10 More dashboards: use and comparison

**Features:** 24 · **Size:** Medium · **Needs:** 2.08, 2.09

**Build**

- **Providers** and **Models:** ranking, cost for each success, limit hits, retirement date, cheaper options with equal abilities.
- **Compare Providers:** two side by side, only above a minimum number of requests and success rate.
- **Activity:** by weekday and hour, calendar.
- **Feature Adoption:** images, documents, tools, streaming, reasoning, caching.
- **Response Quality, first part:** finish reasons, length, refusals, broken formats. Scores follow in release 3.
- **Complexity Impact:** delay and cost by conversation length, input size and tools.

**Tests**

- "Not enough data" appears below the minimum, and no winner is named.

**Done when:** all 24 monitoring pages of the specification exist.

### 2.11 Unusual changes, saved views and reports by email

**Features:** 24 · **Size:** Medium · **Needs:** 2.10

**Build**

- **Traffic & Anomalies:** sudden volume, cost, errors, unusual hours and people far above their normal use. Compare with the same hour of earlier weeks.
- Turn any chart into an alert. Saved views, links that keep the filters, reports by email every day, week or month.
- PDF of any dashboard page.
- Public status page that shows no customer data, switched off at the start.

**New tables:** saved views, report schedules, incidents

**Tests**

- Known spikes in made-up data are found, and a normal Monday morning is not.
- A link never shows more than its reader may see.

**Done when:** a cost jump is reported before a person notices it.

## Part D. Prompts, models and routing

### 2.12 Prompt library

**Features:** 36 · **Size:** Large · **Needs:** 2.01

**Build**

- Prompts with variables, versions, comparison, comments and test cases.
- Development, test and production versions, called by a fixed name through the API and both libraries.
- Approval before production. A production version is never edited, only replaced. Return to the previous one in one step.
- Secrets are refused on saving. Cost, delay and errors for each version.
- Open a prompt in the playground and save from there.

**New tables:** prompts, prompt versions, prompt test cases

**Tests**

- A return to the earlier version works on both Gateway copies within 10 seconds.

**Done when:** a team changes wording in production without a new release of its application.

### 2.13 Routing rules and other names

**Features:** 22 · **Size:** Medium · **Needs:** 2.01

**Build**

- Rules by project, team, tag, time, input size, ability, language and data level. The first rule that fits decides.
- Other names that hide the real model, so it can change without a code change.
- Try a rule with an example request and see which model would answer, and why.
- Every request keeps the rule that decided it.

**New tables:** route rules, model names

**Tests**

- Rules never lead to a model that the project may not use.
- A set of 200 example requests goes to the expected models.

**Done when:** an administrator can explain any routing choice from the request page.

### 2.14 Safe model changes

**Features:** 39 · **Size:** Large · **Needs:** 2.13, 2.12

**Build**

- **Offline test:** saved test cases against the old and new model, compared by people, by fixed rules and side by side.
- **Shadow test:** a copy of some live requests goes to the new model. Answers are never shown to users. Own budget and same privacy rules.
- **Gradual move:** 5%, 25%, 50%, 100%, with a waiting time for each. One conversation stays on one model.
- **Automatic return** when errors, delay or cost pass a limit, with a report.

**New tables:** experiments, experiment results, test sets

**Tests**

- A poor test model is rolled back without a person.
- Shadow calls appear in cost, but not in user success rates.

**Done when:** a model change runs from offline test to 100% with a full record of every decision.

### 2.15 Model retirement assistant

**Features:** 41 · **Size:** Medium · **Needs:** 2.14

**Build**

- Retirement dates from providers, checked every day and confirmed by a person.
- Affected projects, routes, names, prompts and keys, with use in the last 30 days.
- Warnings 90, 30 and 7 days before, or at once.
- Suggested replacements with equal abilities, then a test through 2.14. The owner approves. Only a fallback that was approved before is used automatically.

**New tables:** retirement notices

**Tests**

- With a moved clock, every warning arrives once and on time.

**Done when:** no project in production still calls a model on its last day.

## Part E. Data and operations

### 2.16 Security exports, retention and private networking

**Features:** 26 · **Size:** Large · **Needs:** 2.01

**Build**

- Audit log and findings to security tools, over syslog, webhook and storage, in a common format. Nothing is lost when the target is away.
- Retention for each kind of data and organization, legal hold, and deletion of one person's data with a report.
- Private connections to providers, database and secret store, in the Terraform modules and guide.
- Guides for updates without interruption, a second place for recovery, and yearly key changes.
- Rotation of the encryption key for each organization.

**New tables:** export targets, retention rules, legal holds, deletion requests

**Tests**

- The target is away for an hour: every entry still arrives, in order.
- Data under legal hold is never deleted.

**Done when:** a security team can work from its own tool, and a deletion request is answered with proof.

### 2.17 Privacy-based routing

**Features:** 43 · **Size:** Medium · **Needs:** 2.05, 2.13, 2.16

**Build**

- Levels: public, internal, confidential, restricted. The project sets the start level, and findings can raise it for one request.
- A table of which models and providers are approved for each level.
- Actions: allow, hide values, use an approved model, block.
- Fallback, load balancing, caching, shadow tests and batch jobs obey the same level.

**New tables:** level approvals

**Tests**

- Restricted data is sent through every feature that can move a request. It never reaches a model that is not approved.

**Done when:** the test above is part of every change on GitHub.

### 2.18 Settings as code

**Features:** 40 · **Size:** Large · **Needs:** 2.01

**Build**

- Export and import of all settings as readable files, with references to secrets only.
- Command-line tool: `export`, `plan`, `apply`, `check`. The same steps for Terraform through a provider.
- Preview of changes, approval by a second person, promotion from development to test to production.
- Daily check that warns when production was changed by hand.

**Tests**

- Export, import into an empty copy, export again: both files are equal.
- A file with a secret is refused.

**Done when:** a new environment is built from files, and every production change has an approver.

## Part F. Speed and more AI types

### 2.19 Response caching, equal requests

**Features:** 21 · **Size:** Medium · **Needs:** 2.17

**Build**

- Optional for each project and route. The key covers model, settings, full input, project and data level.
- Stored encrypted, with a time limit and a way to clear it. Streaming works from the cache too.
- Callers can skip the cache. The reply says that it came from the cache, and what was saved.
- Never shared between customers, and never between projects unless switched on.

**Tests**

- Two customers send the same request: no shared answer.
- Cached replies cost nothing in budgets and are counted as requests.

**Done when:** the saving appears in the cost pages and matches a hand calculation.

### 2.20 Response caching, similar meaning

**Features:** 21 · **Size:** Medium · **Needs:** 2.19

**Build**

- Compare meaning with an embedding model inside the region. Off by default, switched on for each route.
- A limit for how close two questions must be, with a trial mode that only records what would have happened.
- Never for requests with tools, personal data, dates or a higher data level.

**Tests**

- A set of question pairs that look alike but need different answers. The share of wrong answers is shown in the documents.

**Done when:** the owner has seen the measured share of wrong answers and decided if this feature stays in.

### 2.21 Batch jobs and priorities

**Features:** 37 · **Size:** Large · **Needs:** 2.01

**Build**

- Upload a file, see the estimate, start, pause, cancel, repeat only failed rows, download results.
- Priorities live, normal and background, each with a longest waiting time.
- Batch prices of a provider where the region allows it. The estimate is reserved from the budget first.
- Own Worker for jobs, so live calls stay fast.

**New tables:** batch jobs, batch rows

**Tests**

- A full background queue does not slow live calls by a measurable amount.
- The server stops halfway: no row is lost or done twice.

**Done when:** a job of 10,000 rows finishes correctly after two forced restarts.

### 2.22 More providers and Claude's own format

**Features:** 9 · **Size:** Medium · **Needs:** 2.01

**Build**

- Adapters for Google Gemini, Groq and any other provider that follows OpenAI's format.
- `POST /v1/messages` for callers that speak Claude's format, translated for every provider.
- Region information for each new provider, checked on the day of building.

**Tests**

- The full provider list from the [test plan](../test-plan.md#provider-tests), and the official Anthropic library against the Gateway.

**Done when:** an application written for Claude can use any allowed model without changes.

### 2.23 Speech

**Features:** 38 · **Size:** Medium · **Needs:** 2.05

**Build**

- Speech to text and text to speech, in OpenAI's formats, with Arabic and English tested.
- File size, length and type limits, and a scan for harmful files. Prices by minute and character.
- Playground pages. Files are deleted after the call unless saving is on.

**Tests**

- Cost, budget and audit work as for chat. A harmful test file is refused.

**Done when:** an Arabic and an English recording become text, with the right cost.

### 2.24 Document ranking and images

**Features:** 38 · **Size:** Medium · **Needs:** 2.23

**Build**

- Ranking of documents for a question. Image creation and editing, with content checks on prompt and result.
- Prices by search and image. Images are stored encrypted, for a limited time.

**Tests**

- Blocked content is refused before the provider is paid.

**Done when:** both types appear in every report like chat.

### 2.25 Live voice

**Features:** 38 · **Size:** Large · **Needs:** 2.23

**Build**

- Design first, and have it approved: long two-way connections, how they are shared between Gateway copies, and how updates end them politely.
- Budgets reserved in small steps while a call runs. Emergency stop ends calls at once.
- Guardrails on the written text of the call.

**Tests**

- 50 calls at the same time for an hour. A budget that runs out ends the call with a clear message.

**Done when:** a call survives normal traffic and stops within 10 seconds of an emergency stop.

## Part G. Finance, developers, finish

### 2.26 Chargeback and invoice matching

**Features:** 25 · **Size:** Large · **Needs:** 2.09

**Build**

- Monthly statement for each project, team and cost centre, with shared cost and discounts. Closed months never change; corrections go into the next month.
- Read provider invoices and usage files, compare with our totals and explain differences.
- Exchange rate fixed for each statement. Export for accounting systems. Approval by finance.

**New tables:** statements, statement lines, provider invoices, differences

**Tests**

- Statements of all projects add up to the month total.
- A made-up invoice with three known differences: all three are found.

**Done when:** finance can close a month without a spreadsheet.

### 2.27 TypeScript library

**Features:** 27 · **Size:** Small · **Needs:** 2.12

**Build**

- `sdk/typescript`: same functions, names and version rules as the Python library, for servers and modern browsers with tokens only.

**Tests**

- The same example set as for Python, against the test model.

**Done when:** every example in the guide can be switched between Python and TypeScript.

### 2.28 Helpers for agent frameworks

**Features:** 27 · **Size:** Medium · **Needs:** 2.27

**Build**

- LangChain, AutoGen and CrewAI, each as an own small package. Tags, run ID and agent name are filled in by themselves.
- Check first which versions are in use. AutoGen has two lines that differ.

**Tests**

- A small agent in each framework runs against the test model, and all of its calls appear as one run.

**Done when:** an agent keeps its run ID through all steps without extra code.

### 2.29 Final tests and version 2.0

**Features:** all of release 2 · **Size:** Large · **Needs:** all earlier steps

**Build**

- Repeat all tests of step 1.36 for the whole product. Update from the newest 1.x version with real-size made-up data, and a tested way back.
- Update guide, security plan, test plan and README.
- Arabic texts, if the owner has a native speaker who can check them. See [Languages](../architecture/languages.md#adding-arabic-later).

**Done when:** a copy with a year of data moves from 1.x to 2.0 without losing a record, and all earlier tests still pass.
