# Release 3: advanced

15 steps. Start after version 2.0. Read [How to use this plan](README.md) first.

As in release 2, the first step designs tables, operations and pages, and the owner approves them. Names below are proposals until then.

| Part | Steps | What it adds |
| --- | --- | --- |
| A. Design | 3.01 | Tables, operations and pages for this release |
| B. Quality | 3.02 to 3.04 | Ratings, automatic scores, routing by quality |
| C. Agents and tools | 3.05 to 3.07 | Approved tools, permissions, records |
| D. Money | 3.08, 3.09 | Forecast and savings advisor |
| E. People and questions | 3.10, 3.11 | Coding assistants, questions about own data |
| F. Trust | 3.12 to 3.15 | Customer keys, evidence for audits, version 3.0 |

## Part A. Design

### 3.01 Design release 3

**Features:** 28 to 32, 42, 45, 46 · **Size:** Large · **Needs:** 2.29

**Build**

- The same work as in step 2.01, for this release.
- If the owner chose to build [E1](enhancements.md#e1-mcp-gateway-earlier) in release 2, take steps 3.05 to 3.07 out of this list.
- Read the current version of the MCP standard and the current terms of each coding tool.

**Done when:** the owner has approved tables, operations and pages.

## Part B. Quality

### 3.02 Ratings from people

**Features:** 29 · **Size:** Medium · **Needs:** 3.01

**Build**

- Thumbs up or down, a reason and a corrected answer, through the API, both libraries and the playground.
- A rating belongs to a request, prompt version, model and team. Comments follow the prompt privacy rules.
- Response Quality page with ratings, refusals and broken formats.

**New tables:** ratings

**Tests**

- Only the caller's own project can rate a request. Repeated ratings replace the first.

**Done when:** a team sees which prompt version people like better, with the number of ratings beside it.

### 3.03 Automatic scoring

**Features:** 29 · **Size:** Large · **Needs:** 3.02

**Build**

- Fixed checks: format, length, needed words and sources present.
- A judge model inside the region that follows a written guide. Its cost has its own budget and tag.
- Compare the judge with people's ratings, and show how often they agree.
- Score samples of live traffic, test sets and experiments from 2.14.

**New tables:** score guides, scores

**Tests**

- The judge does not change its mind when the order of answers is swapped, or the result is thrown away.
- A judge that agrees too rarely with people is not used for decisions.

**Done when:** each score shows its method, sample size and agreement with people.

### 3.04 Routing by quality

**Features:** 29 · **Size:** Medium · **Needs:** 3.03

**Build**

- Choose the cheapest model that reaches a set quality for a kind of task.
- Works only with enough scores, and always keeps a small share on other models to compare.
- Return to the safe model if quality falls. An administrator approves each route.

**Tests**

- A model that gets worse in the test loses its traffic by itself.

**Done when:** a route saves money while its score stays above the limit, shown on one page.

## Part C. Agents and tools

### 3.05 Tool servers through the gateway (MCP)

**Features:** 28 · **Size:** Large · **Needs:** 3.01

**Build**

- Register of tool servers with owner, address, sign-in, region and state. New servers and new tools wait for approval.
- The Gateway speaks MCP to agents and to tool servers, using the current version of the standard.
- Secrets for tools live in the secret store. A tool can act for the person, so rights in the other system stay the same.
- Tool descriptions are treated as untrusted text. A changed description needs a new approval.
- Only addresses on the region's list.

**New tables:** tool servers, tools, tool versions

**Tests**

- The official MCP libraries work against the Gateway. A tool that changes silently is stopped.

**Done when:** an agent uses an approved tool without knowing its address or secret.

### 3.06 Tool permissions, approval and records

**Features:** 28 · **Size:** Large · **Needs:** 3.05

**Build**

- Rights for each tool by project, team, agent and person. Reading and changing are separate rights.
- Risky actions wait for a person, who sees exactly what will happen. Requests end after a time limit.
- Limits, budgets, guardrails and emergency stop for tools. Every tool call is a record in the run.
- Values that look secret are hidden in records.

**New tables:** tool rights, tool calls, tool approvals

**Tests**

- Hidden instructions in a tool result cannot start an action without approval.
- An agent can never do more than the person it works for.

**Done when:** a run shows model calls and tool calls in one timeline, with who approved what.

### 3.07 Agents as managed members

**Features:** 28 · **Size:** Medium · **Needs:** 3.06

**Build**

- Each agent has an owner, purpose, allowed models and tools, budget, limits and end date.
- Its own sign-in, separate from people. One switch stops it everywhere.
- Yearly check includes agents. An agent without an owner is paused.

**Tests**

- A stopped agent can do nothing on any copy within 10 seconds.

**Done when:** an administrator can list every agent, what it may do and what it cost.

## Part D. Money

### 3.08 Forecast

**Features:** 30 · **Size:** Medium · **Needs:** 3.01

**Build**

- Month end and the next 30 days, for organization, project, team and model, with a range, not one number.
- Hidden until 14 full days of data exist. Knows weekdays and month starts.
- Alert when a budget is likely to run out early. Each forecast is later compared with the truth.

**New tables:** forecasts

**Tests**

- On one year of made-up data the truth lies inside the range as often as promised.

**Done when:** the page shows how good earlier forecasts were.

### 3.09 Savings advisor

**Features:** 45 · **Size:** Large · **Needs:** 3.03, 3.08

**Build**

- Suggestions: cheaper model, better caching, shorter prompt, batch, less reasoning, unused hosted servers.
- Each one shows saving, quality comparison, delay and how sure it is.
- Accepting starts a safe change from 2.14. Nothing changes without the owner's approval.
- After 30 days the real saving is compared with the promise.

**New tables:** suggestions, results

**Tests**

- Made-up traffic with five hidden savings: all five are found, and no harmful one is suggested.

**Done when:** each accepted suggestion shows its real saving.

## Part E. People and questions

### 3.10 AI coding tools

**Features:** 42 · **Size:** Medium · **Needs:** 3.01

**Build**

- Guides and settings for tools that allow an own address, starting with Claude Code. Uses the Messages format from 2.22.
- Company sign-in for developers, personal keys with a short life, budgets by developer and team.
- Usage by tool, team and project. Prompt saving is off and cannot be switched on by accident, because source code is sensitive.
- A list of what each tool cannot do through the gateway.

**Tests**

- A real session with each supported tool, against the test model and one real model.

**Done when:** a developer connects a tool in five minutes and sees own use.

### 3.11 Ask your data

**Features:** 46 · **Size:** Large · **Needs:** 3.01

**Build**

- A question becomes a request to the report engine, never free database access. So the numbers equal the dashboards.
- Answer with a sentence, chart, filters used and link to the page. Saved questions.
- Says when data is missing or the question cannot be answered. English and Arabic.
- Uses the rights of the person asking. Never shows prompts or replies.

**New tables:** saved questions

**Tests**

- 100 fixed questions with known answers. Wrong numbers are not accepted, and "I cannot answer this" is.
- Tricks to see other customers' data fail.

**Done when:** the fixed questions are part of every change on GitHub.

## Part F. Trust

### 3.12 Keys controlled by the customer

**Features:** 31 · **Size:** Large · **Needs:** 3.01

**Build**

- Each customer can use an own key in Azure Key Vault or AWS KMS for prompts, chats, files and backups.
- Taking the key away makes the data unreadable within 10 minutes. The page explains this before the customer decides.
- Moving between keys without interruption. Alerts when a key is not reachable.

**New tables:** customer keys, key changes

**Tests**

- After removal of the key, no copy, log, backup or cache can be read.

**Done when:** the removal test passes for every kind of stored data.

### 3.13 Evidence for audits

**Features:** 32 · **Size:** Medium · **Needs:** 3.01

**Build**

- Packages for SOC 2, ISO 27001, ISO 42001, GDPR, HIPAA and the EU AI Act: access checks, changes with approver, backups, incidents, region proof, model list, retention.
- Each file carries a fingerprint and the time. A list shows which control has proof and which does not.
- Clear text on every package: it supports an audit and is not a certificate.

**New tables:** evidence packages

**Tests**

- A changed file is found. A missing proof is shown as missing, never as passed.

**Done when:** an auditor can follow one control from the list to its proof without help.

### 3.14 Whole-product review

**Features:** all · **Size:** Large · **Needs:** 3.02 to 3.13

**Build**

- Remove what nobody uses, after asking the owner. Bring all documents up to date.
- A new security review, focused on agents and tools. New load targets from real use.

**Done when:** no document describes something that does not exist.

### 3.15 Final tests and version 3.0

**Features:** all of release 3 · **Size:** Medium · **Needs:** 3.14

**Build**

- All tests of steps 1.36 and 2.29 again, and an update from the newest 2.x version with a tested way back.

**Done when:** a copy with two years of data moves to 3.0 without losing a record.
