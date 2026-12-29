# Release 1: core product

36 steps, in order. Read [How to use this plan](README.md) first. Feature numbers refer to the [feature list](../feature-list.md).

| Part | Steps | What works at the end |
| --- | --- | --- |
| A. Foundation | 1.01 to 1.04 | The project starts with one command, with nothing from outside |
| B. People and customers | 1.05 to 1.13 | People sign in, and every customer is separate |
| C. First answers | 1.14 to 1.21 | An application gets an answer from any supported provider |
| D. Control | 1.22 to 1.27 | Every call is recorded, limited, budgeted and rescued when a model fails |
| E. Insight and tools | 1.28 to 1.33 | Dashboards, alerts, playgrounds, guide and backups |
| F. Ready to use | 1.34 to 1.36 | Phone, other regions, security and load tests, version 1.0 |

## Part A. Foundation

### 1.01 Bring the designs into agreement

**Features:** all · **Size:** Medium · **Needs:** nothing

**Build**

- Work through every item in [Design corrections](design-corrections.md). Change `database/schema.sql`, `api/tools/build_control_api.py` and the affected documents. No product code yet.
- Rebuild `api/control.openapi.yaml` with the tool, and extend `database/tests/checks.sql` for each new table and rule.
- Update the table and operation counts in the documents.

**Tests**

- `checks.sql`, `check_api.py` and `check_providers.py` all pass on PostgreSQL 18.
- Every new customer table has `organization_id`, row-level security and a separation check.

**Done when:** every item in the corrections list is ticked, and the owner has seen the changes.

### 1.02 Project layout, settings and one start command

**Features:** 47 · **Size:** Large · **Needs:** 1.01

**Build**

- Folders from the [tech stack](../architecture/tech-stack.md#code-layout): `services/gateway`, `services/control`, `packages/shared`, `web/admin`, `infrastructure`.
- Python workspace with uv, Ruff, mypy in strict mode and pytest. Website with Vite, React, strict TypeScript, Vitest and Playwright. Lock files with exact versions for both.
- One settings module in `packages/shared`. It reads the environment, checks everything at start, and stops with a plain message that names the missing or wrong setting.
- `.env.example` in which every setting has a comment and a working start value. The first start creates random secrets by itself and never uses fixed ones.
- `compose.yaml` with PostgreSQL 18, Valkey 9 that saves to disk, Gateway, Control, Worker and website. Images run without administrator rights and contain no build tools.
- Database changes with Alembic. The first change is `schema.sql`. Each part signs in with its own login: `app_sign_in`, `app_control`, `app_worker`, `app_reporting`, `app_platform`, `app_prompt_reader`.
- Addresses that report whether a service is alive and whether it is ready, for each service.
- Structured logs with a request ID. A filter removes prompts, replies, keys, tokens and passwords.
- GitHub Actions: format, types, tests, database checks, API checks, secret scan, library scan, image scan, and a start of the whole product with Compose.
- `CONTRIBUTING.md` and `SECURITY.md`. Ask the owner to switch on private vulnerability reporting in GitHub.

**Tests**

- A fresh copy starts with one command and every service reports ready.
- A missing or wrong setting stops the start with a clear message.
- A log line that contains a made-up key or prompt comes out without it.

**Done when:** a new fork shows green checks on GitHub without any change.

### 1.03 Built-in stand-ins for outside services

**Features:** 47, 6 · **Size:** Medium · **Needs:** 1.02

**Build**

- **Test model:** a small service that answers in OpenAI's chat, responses and embeddings formats, with streaming and token counts. Special model names or messages make it slow, busy, broken, cut off midway or withdrawn, so every failure can be tested.
- **Local mailbox:** an open-source mail catcher in Compose. All mail goes through one mail interface with SMTP settings, so any service can replace it.
- **Local secret store:** an encrypted file on a volume, shared read-only with the Gateway. It sits behind the same interface as Azure Key Vault, AWS Secrets Manager and HashiCorp Vault. Build the interface and the local version now, and Azure Key Vault in 1.14.
- **Trial notice:** Control reports which stand-ins are in use, and the website shows it to administrators on every page until they are replaced.
- An optional command that fills the product with the made-up example data from the designs.

**Tests**

- The same interface tests run against the local secret store and a fake cloud store.
- With `ENVIRONMENT=production`, the product refuses to start with the test model or local mailbox, unless a setting allows it on purpose.

**Done when:** a person without any account can start the product and see a made-up answer from the test model.

### 1.04 Database access, region lock and audit writer

**Features:** 47, 3, 5 · **Size:** Medium · **Needs:** 1.02

**Build**

- One way to open a transaction: it sets `app.organization_id` and `app.user_id`, uses the right login, and cannot be used without an organization, except in named region-wide functions.
- Region settings file: name, web address, time zone, currency, language, approved locations and provider addresses. One file each for `uae`, `eu`, `india` and `us`.
- The start check from [Regions](../architecture/regions.md#rules): stop if a data store or provider address does not match the region.
- Audit writer used by every change: who, what, before, after, reason, address and session. The change and its audit entry are saved together or not at all.
- Shared helpers for pages of results (`limit`, `cursor`), change protection (`ETag`, `If-Match`), UUID version 7 and the common error shape.

**Tables:** `ops.region`, `ops.approved_locations`

**Tests**

- Without an organization set, every customer table returns nothing.
- A failed change leaves no audit entry, and a failed audit entry undoes the change.
- A wrong region setting stops the start.

**Done when:** no code can reach a customer table without going through this layer, and a test proves it.

## Part B. People and customers

### 1.05 Accounts with email and password

**Features:** 1, 2 · **Size:** Medium · **Needs:** 1.03, 1.04

**Build**

- Sign up, verify email, sign in, sign out, forgot password and reset password, following [Identity and access](../identity-and-access.md).
- Argon2id. At least 15 characters, or 8 with a second step. No forced symbols. A list of leaked passwords kept inside the product.
- Links work once: 30 minutes for a password, 24 hours for an email address. Only a fingerprint is stored.
- Slow down and briefly lock after repeated wrong passwords, by account and by address.
- The same answer and the same delay whether or not an account exists.
- A new account waits: it belongs to no organization and can use nothing.

**Tables:** `identity.users`, `identity.password_logins`, `identity.one_time_tokens`

**Operations:** `signUp` `verifyEmail` `signIn` `signOut` `forgotPassword` `resetPassword`

**Tests**

- A link used twice, too late or for another person is refused.
- Answers for known and unknown addresses are equal, also in time.

**Done when:** a person can sign up, confirm the address in the local mailbox and sign in.

### 1.06 Sessions, renewal and devices

**Features:** 2 · **Size:** Medium · **Needs:** 1.05

**Build**

- A secure, HttpOnly, SameSite cookie. No token in browser storage. Access lasts 10 minutes and is renewed with a token that works once.
- Using an old renewal token more than 10 seconds later ends the whole session family.
- Sessions end after 12 hours without use and after 30 days at most. Both are settings.
- Changes are accepted only from the website's own address.
- Device list, sign out of one or all devices, change of name, language, time zone and password.

**Tables:** `identity.sessions`, `identity.refresh_tokens`

**Operations:** `refreshSession` `getMe` `changeMe` `changePassword` `listMySessions` `endMySession` `endAllMySessions`

**Tests**

- A stolen renewal token ends the session.
- Two tabs renewing at the same moment both stay signed in.
- A password change ends all other sessions.

**Done when:** a session can be seen and ended from another device within one access period.

### 1.07 Second step, recovery codes and first setup

**Features:** 2 · **Size:** Medium · **Needs:** 1.06

**Build**

- Authenticator app and ten recovery codes, each usable once. Required for administrators, and for everyone when an organization asks for it.
- "Confirm it is you" for sensitive actions if the last check is older than 10 minutes. Operations marked `x-second-factor` need it.
- A command on the server that creates the first setup link: works once, for one hour, and refuses if a platform owner exists.
- First setup in three parts: own account, second step, emergency account. Nothing else can be set up before all three are done.
- An alert to all platform owners whenever an emergency account signs in.

**Tables:** `identity.second_factors`, `identity.recovery_codes`, `identity.platform_owners`

**Operations:** `finishSecondFactor` `confirmSecondFactor` `listMySecondFactors` `addSecondFactor` `confirmNewSecondFactor` `removeSecondFactor`, plus the setup operations from the [corrections](design-corrections.md)

**Tests**

- The same code is refused the second time.
- An administrator cannot remove the last second step.
- The setup link fails after use, after an hour and when an owner exists.

**Done when:** a fresh copy can be taken from empty to a working platform owner without a default password.

### 1.08 Microsoft company sign-in

**Features:** 1, 4 · **Size:** Medium · **Needs:** 1.07

**Build**

- Authorization code flow with PKCE on the server. Accept only approved tenants, and check issuer, audience, nonce and signature.
- People are recognised by tenant ID and object ID, never by email. Accounts are never joined because emails match.
- A signed-in person can link Microsoft to an existing account.
- Create the person at first sign-in when the organization allows it. Map Entra roles to product roles.
- Company domains, proved with a DNS record.
- The Microsoft button appears only when it is set up, so a fresh copy still works.

**Tables:** `identity.microsoft_identities`, `tenancy.microsoft_tenants`, `tenancy.organization_domains`, `tenancy.microsoft_role_mappings`

**Operations:** `startMicrosoftSignIn` `finishMicrosoftSignIn` `linkMicrosoft` `listDomains` `createDomain` `changeDomain` `verifyDomain` `removeDomain` `listMicrosoftTenants` `createMicrosoftTenant` `changeMicrosoftTenant` `removeMicrosoftTenant` `listMicrosoftRoles` `replaceMicrosoftRoles`

**Tests**

- A small stand-in for Microsoft covers every path, so no real tenant is needed.
- An unknown tenant, a changed token and a token for another application are refused.
- Same email, different object ID: two separate accounts.

**Done when:** all paths pass with the stand-in, and the guide explains how to connect a real tenant.

### 1.09 Organizations, roles, people and invitations

**Features:** 3, 4, 47 · **Size:** Large · **Needs:** 1.07

**Build**

- One permission check, used by every operation. It reads the permission name from the API file, so an operation without a check cannot be added.
- The ten roles from the starting data. Project admins and developers are limited to their projects.
- Organizations: create with first administrator, budget and models; change; suspend. Suspending stops sign-in and calls at once.
- Platform owner totals for each organization: people, requests, cost and budget, without access to requests or prompts.
- People: list, search, suspend, remove, end sessions, give and take roles with an optional end date. The last organization admin cannot be removed.
- Invitations for several addresses, with role, project and team. They work only for the verified address, for 7 days.
- Region pages for approved locations.

**Tables:** `tenancy.organizations`, `tenancy.roles`, `tenancy.role_permissions`, `tenancy.organization_members`, `tenancy.role_assignments`, `tenancy.invitations`

**Operations:** `listOrganizations` `createOrganization` `suspendOrganization` `getOrganization` `changeOrganization` `listLocations` `createLocation` `removeLocation` `listMembers` `getMember` `changeMember` `removeMember` `endMemberSessions` `listRoleAssignments` `createRoleAssignment` `removeRoleAssignment` `listInvitations` `createInvitation` `removeInvitation` `acceptInvitation`

**Tests**

- Every role against every permission, compared with the table in [Identity and access](../identity-and-access.md#roles-and-access).
- For every operation, organization A tries to read, change and delete something of B. Every try fails. From now on, a check on GitHub refuses a new operation without this test.
- Nobody can give a role with more rights than their own.

**Done when:** two customers with similar data live side by side and cannot notice each other.

### 1.10 Projects, teams and service accounts

**Features:** 3, 11 · **Size:** Medium · **Needs:** 1.09

**Build**

- Projects with owner, cost centre, environment, data level, prompt saving, retention, mismatch rule, standard output limit and allowed routes.
- Teams inside one project, with members and leads.
- Service accounts that belong to a project and can never sign in to the website.
- Workload identities: applications sign in with a short-lived token from their own cloud.

**Tables:** `tenancy.projects`, `tenancy.teams`, `tenancy.team_members`, `tenancy.service_accounts`, `tenancy.workload_identities`

**Operations:** `listProjects` `createProject` `getProject` `changeProject` `listTeams` `createTeam` `changeTeam` `removeTeam` `replaceTeamMembers` `listTeamMembers` `listServiceAccounts` `createServiceAccount` `getServiceAccount` `changeServiceAccount` `removeServiceAccount` `listWorkloadIdentities` `createWorkloadIdentity` `removeWorkloadIdentity`

**Tests**

- A team cannot move to another project once it has usage.
- A removed person leaves all teams, and old usage stays with the team.

**Done when:** a project admin can manage own projects and sees nothing of other projects.

### 1.11 Audit log

**Features:** 5 · **Size:** Small · **Needs:** 1.09

**Build**

- Search by person, action, kind, time and result. Changes are shown first, reads on request. CSV export.
- Before and after values, with secrets always masked.
- Sign-ins, refused tries and system actions are recorded too.
- Check that the log is intact. Every hour the newest fingerprint is copied to a separate place, a folder by default.

**Tables:** `ops.audit_events`

**Operations:** `listAuditEvents` `verifyAudit`

**Tests**

- A changed, removed or cut-off entry is found.
- Every operation that changes something leaves exactly one entry.

**Done when:** a test goes through all operations and finds an entry for each change.

### 1.12 Website foundation, sign-in and own account

**Features:** 1, 2 · **Size:** Large · **Needs:** 1.08

**Build**

- shadcn/ui on Base UI, Tailwind with the colors and fonts from [Screens](../screens.md#look), light and dark theme, fonts served by the product itself.
- API types generated from the Control API file. A wrong field name stops the build.
- Page frame: menu by role, organization switch, region, search with Ctrl+K, notifications, account menu, trial notice from 1.03.
- Language files for every text, direction by language, and a made-up right-to-left test language.
- Shared parts: table that becomes a list on a phone, form, dialog that becomes a page on a phone, empty, loading and error states, "No data".

**Pages:** `Side` `Main` `SecondFactor` `SignUp` `Waiting` `ForgotPassword` `NewPassword` `FirstSetup` `FirstSetupCode` `FirstSetupEmergency` `Account`

**Tests**

- Browser tests for sign-up, sign-in, second step, reset and first setup, on computer and phone sizes.
- A text written directly in page code stops the build.
- Automatic accessibility check on every page, WCAG 2.2 level AA.

**Done when:** a person can go from an empty copy to a signed-in platform owner using only the website.

### 1.13 Pages for people, projects and settings

**Features:** 3, 4, 5 · **Size:** Large · **Needs:** 1.10, 1.11, 1.12

**Build**

- The pages below, following the pictures. Numbers that need usage show "No data" until part E.
- Two people changing the same record: the second one sees what changed and can try again.

**Pages:** `Organizations` `People` `InvitePerson` `Projects` `NewProject` `NewTeam` `ProjectSettings` `Team` `AuditLog` `Settings`

**Tests**

- Browser tests: invite a person, accept the invitation, create a project and team, change a role, find the change in the audit log.
- Each role sees only the menu items and buttons it may use. The server refuses the rest as well.

**Done when:** a customer can be set up completely without touching the server.

## Part C. First answers

### 1.14 Provider accounts and secrets

**Features:** 6 · **Size:** Medium · **Needs:** 1.13

**Build**

- Subscriptions, accounts and secrets. A secret can be saved but never read back. Only the last four characters are shown.
- Change of a secret in three moves: test the new one, switch over, remove the old one after the last running call.
- Restoring an old secret needs a second person. Reminder after 90 days.
- Connection test that also checks the region. An account that fails the region check is saved but switched off.
- Addresses must be on the region's list. Block private addresses, except for servers marked as our own, to stop calls to internal systems.
- Azure Key Vault as the first cloud secret store. The Gateway keeps secrets in memory for at most 5 minutes.

**Tables:** `gateway.provider_subscriptions`, `gateway.provider_accounts`, `gateway.credential_versions`

**Operations:** `listSubscriptions` `createSubscription` `changeSubscription` `removeSubscription` `listAccounts` `createAccount` `getAccount` `changeAccount` `removeAccount` `testAccount` `listCredentials` `saveCredential` `restoreCredential`

**Pages:** `Providers` `AddAccount`

**Tests**

- No answer, log line, error or audit entry ever contains a secret. A test searches for one everywhere.
- A secret is changed while calls are running, and no call fails.

**Done when:** the test model and one real provider can be connected in the website, with no change to code.

### 1.15 Model catalog, abilities and retirement

**Features:** 7, 8 · **Size:** Large · **Needs:** 1.14

**Build**

- Catalog of providers, models and abilities, loaded from a release file in the repository. Abilities have dates, so old requests keep their meaning.
- Look for models in an account, compare with the catalog and show new, changed and missing ones.
- Test every ability with small real calls and store the result: chat, streaming, tools, images, documents, fixed answer format, reasoning levels, longest input.
- States: preview for chosen projects, approved, blocked, retired. A model needs a price and an approved location before it can be used.
- Models allowed for each project, with optional end date.
- A withdrawn model is marked as retired after the first such answer, and its owner is told.

**Tables:** `catalog.providers`, `catalog.models`, `catalog.model_capabilities`, `gateway.deployments`, `gateway.project_models`

**Operations:** `listCatalogModels` `getCatalogModel` `listProviders` `createProvider` `changeProvider` `addCatalogModel` `changeCatalogModel` `setCapabilities` `discoverModels` `listDeployments` `createDeployment` `getDeployment` `changeDeployment` `removeDeployment` `listProjectModels` `allowProjectModel` `removeProjectModel`

**Pages:** `Models` (models part) `ModelDetail` `AddModel`

**Tests**

- A model outside the region cannot be added, changed into use or called.
- A model without a price is refused.

**Done when:** a new model of the test provider is found, tested, priced and allowed for one project in the website.

### 1.16 Prices, exchange rates and calculator

**Features:** 8 · **Size:** Medium · **Needs:** 1.15

**Build**

- Prices with start dates for input, cached input, cache writes, output, reasoning, long-context steps and hours. Old prices never change.
- Import and export as files. An automatic price update only proposes a change, it never approves one.
- Public prices for the region and contract prices for one organization. A second person approves every price.
- Internal rate and real hosting cost for models we host. The two are never added together.
- Exchange rates for display. Costs stay in US dollars, as exact decimal numbers, never as floating point.
- Calculator for one call and for a day.

**Tables:** `catalog.price_versions`, `catalog.price_lines`, `catalog.exchange_rates`, `usage.hosting_costs`

**Operations:** `listPrices` `proposeContractPrice` `approveContractPrice` `proposePublicPrice` `approvePublicPrice` `estimateCost` `listExchangeRates` `addExchangeRate` `listHostingCosts` `addHostingCost`

**Pages:** `Prices` `ChangePrice`

**Tests**

- Two approved prices can never overlap. Nobody approves an own proposal.
- Calculator results equal hand-made examples to the last decimal.

**Done when:** a price change starts on its date without altering the cost of any earlier request.

### 1.17 Published settings and the Gateway frame

**Features:** 9, 18 · **Size:** Large · **Needs:** 1.16

**Build**

- Control checks all settings of an organization together, then publishes a numbered, signed version.
- Each Gateway copy is told at once, looks for itself every 5 seconds, checks the signature, switches completely, saves a copy on disk and reports its version.
- The Gateway has no database login. A test stops the build if its code imports a database library.
- Frame for the nine steps of [the life of one call](../architecture/gateway-internals.md#the-life-of-one-call), with one module for each step.
- All 22 error codes from `api/gateway.openapi.yaml`, with the right status, `x-should-retry` and `Retry-After`.
- OpenTelemetry traces with a child span for each attempt, switched off unless an address is set. No prompts in traces.

**Tables:** `ops.settings_releases`, `ops.gateway_instances`

**Operations:** `listReleases` `getRelease` `listInstances`

**Tests**

- A wrong signature or broken version keeps the old one and raises an alert.
- With Control, database and Valkey stopped, a restarted Gateway still has its settings.

**Done when:** a change in the website reaches both Gateway copies within 5 seconds.

### 1.18 API keys and tokens

**Features:** 11 · **Size:** Medium · **Needs:** 1.17

**Build**

- Keys that start with `gw_<region>_`, shown once and stored as a fingerprint. Project, team, owner, models, allowed addresses and end date.
- Replace a key with a period in which both work. Revoke at once.
- Short-lived signed tokens from approved issuers for workload identities. The team named in a token is checked.
- A key for another region gets the error `wrong_region`.
- Developers manage only their own keys.

**Tables:** `gateway.api_keys`, `gateway.api_key_models`

**Operations:** `listApiKeys` `createApiKey` `rotateApiKey` `revokeApiKey` and, in the Gateway, `listModels` `getModel`

**Pages:** `ApiKeys`

**Tests**

- Revoking a key, suspending its owner or closing its project stops the next call.
- `listModels` shows exactly what a key may use.

**Done when:** a key made in the website works with the official OpenAI library for `listModels`.

### 1.19 First answer: chat, with streaming

**Features:** 9 · **Size:** Large · **Needs:** 1.18

**Build**

- `POST /v1/chat/completions` in OpenAI's format. Unknown fields are refused.
- The adapter interface: request, reply, stream, errors, token counts, finish reason and region. First adapter: OpenAI's format, for the test model, OpenAI, vLLM and Ollama.
- Checks before sending: size, context length, media, tools, reasoning. Each project adjusts or refuses, and every change comes back as a warning.
- The `gateway` part in every reply: request ID, run ID, model, provider, region, attempts, cost and warnings.
- Always send `store: false`. Refuse tools that run at the provider.
- If the caller leaves, stop the model call and count what was used.
- Time limits from [Gateway inner workings](../architecture/gateway-internals.md#time-limits).

**Operations:** `createChatCompletion`

**Tests**

- The official OpenAI library works for Python and JavaScript, normal and streaming.
- Streams that are slow, silent, broken or cut off end with the right code.
- Added time stays under 30 ms for 95% of calls.

**Done when:** the first real answer travels through the whole product and its cost is correct.

### 1.20 Responses format and embeddings

**Features:** 9 · **Size:** Medium · **Needs:** 1.19

**Build**

- `POST /v1/responses`, including tools together with reasoning. Refuse `previous_response_id`, `conversation` and `background`.
- `POST /v1/embeddings` for one text or many. Never fall back to a model with another vector space.
- Translation between the two chat formats when a model speaks only one of them.

**Operations:** `createResponse` `createEmbedding`

**Tests**

- The same conversation in both formats gives equal token counts and cost.
- Every event of a stream is checked by the official library.

**Done when:** all five operations of the Gateway API pass `api/tests/check_api.py` against the real Gateway instead of the stand-in.

### 1.21 The other providers

**Features:** 9 · **Size:** Large · **Needs:** 1.20

**Build**

- Adapters for Anthropic (Messages), Azure Foundry (three formats), Amazon Bedrock (Converse) and Amazon SageMaker (chat format).
- Cloud identity for Azure and Amazon, so no key is needed there.
- The rules in [Providers](../architecture/providers.md#rules-for-every-adapter): same meaning or clear refusal, same token counts, same finish reasons, same error codes.
- Recorded answers for each provider, without secrets, so tests need no account. A nightly live test runs only when keys are set.
- One guide page for each provider: how to connect it, and what works in which region.

**Tests**

- The full list in the [test plan](../test-plan.md#provider-tests) for every adapter.
- Cached tokens are counted the same for all providers.

**Done when:** the same request with an image and a tool works with every adapter, using recorded answers.

## Part D. Control

### 1.22 Request tags

**Features:** 12 · **Size:** Medium · **Needs:** 1.20

**Build**

- Tags from the request body and the `Gateway-Tags` header. The body wins. Person, team, organization and environment always come from the key or token.
- Run ID created when missing.
- Register of names: new names are unreviewed. An administrator can approve, block, rename or merge them.
- A rule for each tag: optional, warning only, or required from a date. A preview shows which keys would be refused, and owners can be reminded.

**Tables:** `usage.tag_values` and the tag rules table from the [corrections](design-corrections.md)

**Operations:** `listTags` `createTag` `changeTag`

**Tests**

- A required tag that is missing gives `tag_required` in production and a warning in development.
- Merged names count together in all reports, also for the past.

**Done when:** the rule for one tag can move from warning to required without a restart.

### 1.23 Usage records, queue and Worker

**Features:** 12, 5 · **Size:** Large · **Needs:** 1.22

**Build**

- One usage record for each finished request, checked against `api/usage-record.schema.json`, sent through a Valkey stream.
- If the queue is away, records wait on the Gateway's own disk. The last minute is kept and sent again after a restart.
- The Worker saves request, attempts, cost lines and warnings together, and ignores repeats.
- Optional saving of prompts: off, sampled, redacted or full. Encrypted with a key for each organization, deleted after the project's period.
- Reading a saved prompt needs the prompt reader role and a reason. Every view is in the audit log.
- Request list, one request with its attempts, and one run with all its calls.
- Jobs for deletion by age, with a list of runs and results.

**Tables:** `usage.requests`, `usage.attempts`, `usage.cost_lines`, `usage.request_warnings`, `usage.request_contents`, `ops.job_runs`

**Operations:** `listRequests` `getRequest` `readContent` `getRun` `listJobs`

**Tests**

- Stop the Worker, Gateway, queue and database in turn while calls run. Every request is saved exactly once.
- The [worked example](../dashboard-formulas.md#worked-example) gives the exact result.
- Ten thousand random calls end at the same total as a simple count.

**Done when:** no crash in the test loses or doubles a record.

### 1.24 Routes, retries, fallback and load balancing

**Features:** 10, 33 · **Size:** Large · **Needs:** 1.23

**Build**

- Routes with steps and shares. Sharing by weight, fewest running calls or shortest delay.
- Retries, fallback and pausing of failing accounts with the values from [Retries and fallback](../architecture/gateway-internals.md#retries-and-fallback). The state is shared between Gateway copies.
- Leave an account before it reaches the provider's limit. Keep a conversation on one account.
- Fallback obeys the same project, region, ability and budget rules as the first choice.
- No change of model after the first part of a stream.
- `Idempotency-Key` for one hour, with the reply stored encrypted.

**Tables:** `gateway.routes`, `gateway.route_targets`

**Operations:** `listRoutes` `createRoute` `getRoute` `changeRoute` `removeRoute`

**Pages:** `Models` (routes part) `AddRoute`

**Tests**

- One account full while another has room: no failed user request.
- A rescued request counts as one success and two attempts.
- Fallback can never reach a model that the project may not use.

**Done when:** the test model can be switched off during traffic and callers notice only a short delay.

### 1.25 Limits and emergency stop

**Features:** 11, 34 · **Size:** Medium · **Needs:** 1.24

**Build**

- Limits for requests a minute, tokens a minute and calls at the same time, by key, person, team, project, organization and model.
- One script in Valkey checks stops, limits and budgets together and reserves everything or nothing.
- Emergency stop for a model, key, person, project or provider: preview of who is affected, reason, end time, let running calls finish or cancel them.
- No second step is needed to stop. Lifting a security stop needs a second person.
- Behaviour when Valkey is away: continue for 60 seconds, then refuse.

**Tables:** `gateway.limits`, `gateway.emergency_stops`

**Operations:** `listLimits` `createLimit` `changeLimit` `removeLimit` `listStops` `previewStop` `startStop` `liftStop`

**Pages:** `Stop`

**Tests**

- 200 calls sent together against a limit of 50: exactly 50 pass.
- A stop works on every copy within 10 seconds.

**Done when:** both controls hold under load with two Gateway copies.

### 1.26 Budgets

**Features:** 13 · **Size:** Large · **Needs:** 1.25

**Build**

- Budgets for organization, project, team, person and key, by day, week or month, in the budget's time zone.
- Reserve the highest possible cost before the call, and correct it afterwards. All rules are in [Budgets](../architecture/gateway-internals.md#budgets).
- At the limit: alert only, block, or move to a cheaper route from a set percentage.
- Alerts at 50%, 80% and 100%, once for each period.
- Rebuild the live counters from saved requests after a loss.
- Playground use counts for the chosen team.

**Tables:** `gateway.budgets`, `gateway.budget_periods`

**Operations:** `listBudgets` `createBudget` `getBudget` `changeBudget` `removeBudget` `listBudgetPeriods`

**Pages:** `Budgets`, and the budget parts of `Team` and `NewTeam`

**Tests**

- Many calls at once never pass a budget, not even for a moment.
- A month starts at midnight in Dubai for a Dubai budget.
- A full team budget stops only that team.
- A Gateway copy that dies gives its reservation back.

**Done when:** thousands of random calls with crashes end at the exact total, and no budget was passed.

### 1.27 Access requests and yearly check

**Features:** 35, 4 · **Size:** Medium · **Needs:** 1.26

**Build**

- Ask for a model, key, higher limit or bigger budget, with reason, expected cost and end date.
- The person who decides sees the effect on the project budget. Comments, reminders and optional automatic approval for low cost.
- An approval changes the setting at once. Temporary access ends by itself.
- Yearly check of people, roles, keys and temporary access. Nobody decides about themselves. People without a decision by the end date are suspended.

**Tables:** `tenancy.access_requests`, `tenancy.access_request_decisions`, `tenancy.access_request_comments`, `tenancy.access_reviews`, `tenancy.access_review_items`

**Operations:** `listAccessRequests` `createAccessRequest` `getAccessRequest` `decideAccessRequest` `withdrawAccessRequest` `listComments` `addComment` `listAccessReviews` `createAccessReview` `getAccessReview` `listReviewItems` `decideReviewItems`

**Pages:** `AccessRequests` `AskAccess` `AccessReview`

**Tests**

- Own requests cannot be approved, in the API and in the database.
- Access that ended is refused on the next call.
- The yearly check can never suspend the last administrator.

**Done when:** a request goes from question to working access without an administrator changing any setting by hand.

## Part E. Insight and tools

### 1.28 Report engine, Overview and Requests

**Features:** 14 · **Size:** Large · **Needs:** 1.26

**Build**

- Every formula from [Dashboard formulas](../dashboard-formulas.md) once, in one module. No page calculates by itself.
- One filter bar for all pages: own usage or all, time, project, team, model, provider, result, environment, tags. The server enforces the scope.
- Documentation examples and test calls are left out unless switched on. Overview refreshes every 30 seconds, and every page shows when it was last updated.
- Fixed as-of time while a person moves between pages. Times stored in UTC and converted once.
- CSV export with the same numbers as the page.
- Recharts through shadcn/ui, with colors that belong to a model everywhere, a text for screen readers and a table view.
- Overview with the picture "Where requests went".

**Operations:** `getReport` (overview, projects)

**Pages:** `Overview` `OverviewDark` `Requests`, and the numbers on `Projects`, `Team` and `Organizations`

**Tests**

- The worked example, on the API and on the page.
- Every percentage stays between 0 and 100. A period without traffic shows "No data".
- Overview for 30 days in under 2 seconds with one year of data from `one-year-of-traffic.sql`.

**Done when:** totals agree between Overview, Requests and CSV for the same fixed period.

### 1.29 Errors, Latency, Fallback, Cost and Tag coverage

**Features:** 14 · **Size:** Large · **Needs:** 1.28

**Build**

- **Errors:** grouped by cause, with provider code and gateway code side by side, and how many were rescued.
- **Latency:** median, p95, p99, first part, and time by step for the same set of requests. "Not enough data" below the minimum.
- **Fallback:** tried, rescued, time lost, extra cost, by route and reason.
- **Cost:** by day, model, team and type of token. Parts always add up. Notice for requests without a price. Idle cost of own servers.
- **Tag coverage:** by requests and by spend, callers without tags, and the form that makes a tag required.

**Operations:** `getReport` (errors, latency, fallback, cost, tag-coverage)

**Pages:** `Errors` `Latency` `Fallback` `Cost` `Coverage`

**Tests**

- Tagged plus untagged spend equals total spend. Teams plus "No team" equal the project.
- Blocked and cancelled requests never change the success rate.

**Done when:** all eight main dashboards show equal totals for the same period.

### 1.30 Live health and alerts

**Features:** 15 · **Size:** Large · **Needs:** 1.29

**Build**

- State of every account and model over 5 minutes. With fewer than 20 real calls, test calls decide. Test calls cost little and are left out of reports.
- State of our own parts: Gateway copies, Control, database, Valkey, queue.
- Alert rules with several ways to tell people: in the product, email, Teams, Slack, webhook. Webhook addresses are secrets.
- A rule shows how often it would have fired in the last 30 days.
- One alert for one problem. It closes when the problem ends. Failed messages are sent again.
- Starting rules: budget steps, model down, many errors, key or secret near its end, emergency account used, key not used for 30 days.
- Personal notifications in the page header.

**Tables:** `ops.health_checks`, `ops.notification_channels`, `ops.alert_rules`, `ops.alerts`, `ops.notifications`

**Operations:** `getHealth` `getReport` (live-health) `listChannels` `createChannel` `changeChannel` `removeChannel` `testChannel` `listAlertRules` `createAlertRule` `getAlertRule` `changeAlertRule` `removeAlertRule` `listAlerts` `acknowledgeAlert` `listMyNotifications` `markNotificationsRead`

**Pages:** `LiveHealth` `Alerts` `AddRule`

**Tests**

- Switching off the test model gives one alert, and switching it on again closes it.
- No alert text contains a prompt or secret.

**Done when:** a failure shows on the page within a minute and reaches the local mailbox.

### 1.31 Playgrounds

**Features:** 16 · **Size:** Large · **Needs:** 1.26

**Build**

- **Chat:** one message to two models side by side, streaming, saved chats that can be renamed, pinned and deleted.
- Settings checked against the model before sending: creativity, longest answer, reasoning, tools, answer format, stop words, images and documents.
- Cost, time and request link for each reply. Copy as code. Open a saved request again in the playground, if the person may read it.
- Chats are encrypted and visible only to their owner. Replies are shown as safe text, never as working web code.
- **Embeddings:** compare several texts, show closeness, copy the numbers.
- Calls pass through Control, so no key reaches the browser. Budgets and limits apply as usual.

**Tables:** `usage.playground_conversations`, `usage.playground_messages`

**Operations:** `listConversations` `createConversation` `getConversation` `changeConversation` `removeConversation` `listMessages` `sendMessage` `tryEmbeddings`

**Pages:** `Playground` `Embeddings`

**Tests**

- A reply that contains web code does nothing in the browser.
- An administrator cannot open another person's chat.

**Done when:** a new person can compare two models within a minute after signing in.

### 1.32 API guide, Python library and release notes

**Features:** 17 · **Size:** Medium · **Needs:** 1.24

**Build**

- Guide inside the product: first call, keys, tags, streaming, second models, embeddings, tools, images, reasoning, errors and retries, limits. Reference made from the API file.
- Every example runs in the automatic tests against the test model.
- `sdk/python`: a thin library on top of the official OpenAI library, normal and async, with tags, typed `gateway` part and token sign-in. Own version number.
- Release notes from one file, with changes that need action marked clearly.
- Rules for changes: a new version for breaking changes, 12 months of notice.

**Pages:** `ApiGuide` `ReleaseNotes`

**Tests**

- All examples in the guide work when copied.
- The library passes its tests against the oldest and newest supported Gateway.

**Done when:** a developer who has never seen the product makes a first call using only the guide.

### 1.33 Backups, checks and approved restore

**Features:** 18 · **Size:** Medium · **Needs:** 1.30

**Build**

- A settings copy every night, before each change and on request. Compare any two copies.
- Preview of a restore in plain words. A second administrator approves it. Secrets are never inside.
- Checks for missing prices, routes without a second model, old secrets, unused keys, wrong region and copies that lag behind.
- Database backup and restore scripts with encryption, stored in a folder by default and in cloud storage by setting. A guide for the restore test.

**Operations:** `checkSettings` `askRestore` `approveRestore`, plus the backup operations from the [corrections](design-corrections.md)

**Pages:** `Backups`

**Tests**

- An automatic test makes a backup, starts an empty copy, restores it and compares the totals.

**Done when:** a broken change is undone in minutes, with two names in the audit log.

## Part F. Ready to use

### 1.34 Phone, right-to-left and accessibility

**Features:** 14, 16 · **Size:** Medium · **Needs:** 1.33

**Build**

- Compare every page with its phone picture: tables become lists, forms become pages, menu from the top, targets of at least 44 pixels.
- Every page in the made-up right-to-left language, and with texts 40% longer.
- Keyboard only, screen reader, contrast and reduced motion.

**Pages:** all files that start with `Phone` in `design/`, and `TeamArabic`

**Tests**

- Picture comparison for each page on computer and phone, in light, dark and right-to-left.
- Main tasks in current Chrome, Edge, Safari and Firefox.

**Done when:** every page passes in all four forms, and the owner has compared them with the designs.

### 1.35 New regions from settings

**Features:** 47 · **Size:** Medium · **Needs:** 1.33

**Build**

- Settings files for EU, India and US, with approved locations and models from [Regions](../architecture/regions.md#models-that-run-inside-each-region), checked again on the day of building.
- Terraform modules in `infrastructure` that the owner can use later: network, database, fast store, secret store, containers. Mark them as not yet tried on a real cloud. Do not create any cloud resource.
- Rules for the outgoing network that allow only listed addresses.

**Tests**

- Start two regions next to each other. No request, record, backup or email of one appears in the other.
- A call to an address outside the list fails.

**Done when:** a new region starts from its settings file alone.

### 1.36 Final tests and version 1.0

**Features:** all of release 1 · **Size:** Large · **Needs:** all earlier steps

**Build**

- The load targets and failure tests from the [test plan](../test-plan.md), as commands anyone can repeat.
- A security review of the whole code against the [security plan](../security-plan.md), with a test for each protection.
- Signed images, a list of all parts inside them, and a release with notes.
- README for a person who forks the repository: start, connect a provider, email, web address, Microsoft sign-in, update, backup.

**Tests**

- Everything under [Tests that must pass before launch](../build-order.md#tests-that-must-pass-before-launch).
- A fresh fork on another computer: start, first setup, first answer.

**Done when:** the checklist is complete. The outside security test and the legal check stay open for whoever runs a copy for real users.
