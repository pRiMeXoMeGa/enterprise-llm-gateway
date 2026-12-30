# Step 1.01: Making the designs agree

**Finished:** December 29, 2026 · **Pull request:** [#1](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/1) · **Plan:** [release 1, step 1.01](../build-plan/release-1.md#101-bring-the-designs-into-agreement)

## In one sentence

Before writing any product code, we made sure that the page drawings, the database plan and the API plan all describe the same product.

## Why this step was needed

The product was planned in three separate pieces:

1. **The page drawings** show what people will see on the screen.
2. **The database plan** says what information is stored, and where.
3. **The API plan** lists every action the website can ask the system to do, such as "invite a person" or "change a budget".

The drawings were made last. So in some places a page showed something that the database could not store, or that the API had no action for.

Think of a house: the architect drew a window, but the builder's plan has a solid wall there. If nobody notices, the builder finds out halfway through. It is much cheaper to fix the plans first.

## What we did

### We fixed 21 mismatches

A list of 19 known mismatches (called C1 to C19) was written before this step. While working through it, we found two more (C20 and C21). All 21 are now solved. Some examples, in plain words:

- **A project's answer length.** A page let people set the usual maximum length of an AI answer for a project, but the database had nowhere to keep it. We added it, with a start value of 8,000 tokens (roughly 6,000 words).
- **Teams in invitations.** The "invite a person" page lets you pick a team, but an invitation could not remember a team. Now it can.
- **Rules for labels on requests.** A page showed rules like "this label is required from next month", but there was no place to store such rules. We added one.
- **Alerts to more than one place.** An alert could go to only one channel and had no list of people. Now an alert can go to several channels and several people.
- **Totals for the platform owner.** The platform owner must not read a customer's requests, but a page showed requests and cost for each customer. We added a safe way that gives only the totals, never the details.
- **Settings for sign-in.** A page let a company turn email sign-in off and require a second sign-in step, but those settings did not exist. Now they do.
- **Saved chats and who pays (C20).** The Playground shows which team pays for a chat, but a saved chat did not remember the team.
- **Saving failed requests (C21).** Project settings offered "save failed requests", which the database did not allow.

Every item is ticked in [design corrections](../build-plan/design-corrections.md), with a note on how it was solved.

### What changed in the plans

- **Database plan:** 7 new tables, for 74 in all, plus new columns and rules. Each new table that holds a customer's data has a customer number on every row, and a rule that lets each customer see only their own rows.
- **API plan:** 23 new actions, for 209 in all. The API file is never edited by hand. A small tool builds it, and building it twice gives exactly the same file.
- **Documents:** counts and rules were updated everywhere. The owner's answers were written down in the [decisions](../decisions.md) file.

## Choices the owner made

- **Start values:**
  - An email confirmation link works for 24 hours.
  - One period of access lasts 10 minutes before it is renewed.
  - A session ends after 12 hours of doing nothing, and after 30 days in any case.
  - Lists show 50 rows at a time, at most 200.
- **How we work:** one branch and one pull request for each step. The owner accepts each one.
- **First cloud store for secrets:** Azure Key Vault.
- **Example data:** only when someone asks for it, with one command.
- **Models each company may use:** a new list for each company. Only the platform owner changes it.
- **Second sign-in step:** a new company requires it from everyone, from day one.
- **Fonts and colors:** they stay exactly as drawn.

## How we know it works

All checks ran on a fresh, empty PostgreSQL 18 database:

| Check | Result |
| --- | --- |
| Database checks | 100 of 100 passed (53 of them new) |
| API checks | 33 of 33 passed (8 of them new) |
| Provider checks | 6 of 6 passed |

- The new checks were written first, and they failed before the plans were changed. That proves they really test something.
- For every new customer table, a check shows that customer B cannot read or add rows of customer A.
- A speed test with 1.8 million made-up requests, one year's worth, also ran without errors.

## Left for later steps

- The Settings page says two emergency accounts are always needed, but first setup creates only one. Step 1.07 decides when the second one is made.
- The job that ends the yearly access check is designed here, and built in step 1.27.
- Nothing yet stops a project from getting a route that belongs to another project of the same company. Step 1.24 should refuse it.

## Where to find it

- Database plan: `database/schema.sql`, and its checks in `database/tests/checks.sql`
- API plan: `api/control.openapi.yaml`, built by `api/tools/build_control_api.py`
- The list of mismatches: `docs/build-plan/design-corrections.md`
