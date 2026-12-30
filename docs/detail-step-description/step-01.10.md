# Step 1.10: Projects, teams, and accounts for applications

**Finished:** December 30, 2026 · **Pull request:** [#11](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/11) · **Plan:** [release 1, step 1.10](../build-plan/release-1.md#110-projects-teams-and-service-accounts)

## In one sentence

A company can now split its work into projects, put its people into teams inside them, and give its applications their own accounts, and someone in charge of one project sees only that project.

## Why this step was needed

A company rarely uses AI for just one thing. A support chatbot, a search tool and a nightly report are separate pieces of work. They often have their own budgets, people and rules. For example, the chatbot may handle private customer data while the search tool doesn't.

A **project** holds one such piece of work. A **team** is a group of people inside a project, so usage and costs can be split further. An **application** that calls AI models (a program, not a person) needs an account too, one that keeps working when the person who set it up leaves.

## What we built

### Projects

- **Each project has:** an owner (the person to contact), a cost centre for the finance department, whether it is for development, testing or real use, how private its data is, and a few rules for AI calls.
- **Saving prompts starts switched off.** Someone has to choose to turn it on, and that choice goes into the change log.
- **The routes it may use** can be given when the project is created. A route is a named way to reach AI models. A route made for one project can't be given to another.
- **A project can be archived.** Everything in it stays, but nothing new goes in.
- The **owner gets no extra rights** from being the owner. Being project admin is a separate role, given on purpose, as the owner decided.

### Teams

- A team lives in one project and has members. A **lead** can later see each member's usage, not just the team's total.
- **A team can move to another project only while it has no usage.** Once AI calls have been counted for it, it stays put, so old reports never change.
- **Removing a team archives it and takes its people out.** Its old usage stays with it.
- **A person who is removed from the company leaves every team.** The usage they caused stays with the team it belonged to.

### Accounts for applications ("service accounts")

- A service account belongs to a project, so it survives staff changes.
- **It is not a person, so it can never sign in to the website.** It has no password, no membership and no role.
- It can be suspended, and later brought back, or removed. Removing it also cuts off everything it could sign in with.

### Signing in from the application's own cloud ("workload identities")

- A company's cloud can hand its applications short tokens that prove who they are. Here a company records which tokens may act as which service account. Checking real tokens comes in step 1.18.
- **The token's issuer must be on the region's own list.** Each region file now has a list of token issuers, empty to start, as the owner decided. Data must stay in its region, so the product may contact only addresses the region allows.
- An address inside the product's own network never counts as an issuer, so nobody can point the product at its own database.
- **Every token must name the company it is for.** The company's own address in the product goes into the token, so a token for one company never works for another. Nobody can claim another company's application, or even find out that it is used, as the owner decided.
- Adding or removing one asks for a fresh code from the authenticator app, because it is a way in.

### "Only my own project"

- Until now, a project admin or developer role gave nothing at all. **Now it works, but only in its own project.**
- Someone with that role sees only their own projects, with their teams and service accounts. Any other project answers "nothing was found", as if it didn't exist.
- Creating a new project is for the whole company, so a project role isn't enough for that.
- A developer can look at their project but change nothing.

## Keeping customers apart

- Every new action was tried by another company's administrator, both through the other company's address and through their own address with the other company's numbers. Every try found nothing, and nothing changed.
- The test from step 1.09 now covers these actions too, so a new action without such a try fails the checks on GitHub.

## How we know it works

- New tests for every part above, including the two the plan asked for: a team with usage can't move, and a removed person leaves all teams while their old usage stays.
- Each important rule was switched off on purpose, one at a time, and a test failed each time. Two rules had no test yet; tests were added for them.

## What the independent check found

A separate reviewer went through the step as if someone else had built it, and tried to break it. It found nine problems. Each real one got a test that failed first, and then a fix:

- **An invitation could put someone into a removed team.** Now removing a team also withdraws the invitations for it, and nobody can be invited into an archived team or project.
- **Someone removed at the very moment their team was changed could stay in the team.** Now the team change waits for the removal and then sees it.
- **One test could never fail.** It checked that a project role opens nothing else, but used a page that role could never open anyway. Now a project admin and a developer try the company's own pages. A new test also makes sure every action on projects is tried on another project.
- **An issuer written as `HTTPS://` in capitals caused an error** instead of a plain "not allowed". Fixed.
- **One company could claim another's application, or find out it is used.** The owner chose to have every token name its company, as described above.
- **A page cursor made up by hand caused an error** instead of a plain "not valid". Fixed, also on the lists from step 1.09.
- **The API file allowed creating a service account that is already removed.** It now matches the code.
- **The region file accepted a private name or a bare address as a token issuer,** though the documents said it never would. Now both are refused.
- A piece of repeated code in the region checks was merged.

## Choices the owner made

- **Token issuers:** a new list in each region file, empty at the start.
- **Project owners:** no automatic role.
- **Token audience:** always the company's own, so tokens never cross from one company to another.

## Left for later steps

- **1.13** builds the pages. It must decide what a project admin may see of the company, for example a short list of people to put in a team.
- **1.18** checks real tokens from the token issuers, and accepts only those that name their own company.
- Routes, budgets and keys for projects come in their own steps.

## Where to find it

- Projects, teams and service accounts: `services/control/src/llm_control/projects.py`, and their addresses in `projects_api.py`
- "Only my own project": `PROJECT_SCOPED` in `operations.py`, and `in_projects` in `permissions.py`
- The list of token issuers: `token_issuer_hosts` in each file in `packages/shared/src/llm_shared/regions`
- The tests: `services/control/tests/test_projects.py`
