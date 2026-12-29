# Design corrections

The pages were drawn after the database and the API were designed. This list showed where they did not match. Step [1.01](release-1.md#101-bring-the-designs-into-agreement) solved all of them on December 29, 2026, before any product code was written.

Checked on December 29, 2026 against `database/schema.sql`, `api/control.openapi.yaml` and the pages in `design/`. C20 and C21 were found during step 1.01.

## Database and API

| No. | What is missing | Where it is needed | Proposed solution |
| --- | --- | --- | --- |
| C1 | No field for the project's standard output limit | Decision of 8,000 tokens; `ProjectSettings` | Add it to `tenancy.projects`, start value 8,000 |
| C2 | A project allows models, but the page shows routes | `ProjectSettings`, `NewProject` | Add `gateway.project_routes`. A call must pass both lists |
| C3 | No percentage for moving to the cheaper route | [Budgets](../architecture/gateway-internals.md#near-and-at-the-limit) | Add it to `gateway.budgets`, start value 80 |
| C4 | Published settings have a checksum but no signature | [Settings](../architecture/gateway-internals.md#settings-from-control-to-the-gateway) | Add signature and key name to `ops.settings_releases` |
| C5 | Invitations cannot name a team | `InvitePerson` | Add the team to `tenancy.invitations` and to `createInvitation` |
| C6 | No place for tag rules: optional, warning, required from a date | `Coverage` | New table `usage.tag_rules`. New operations to list, change and preview rules, and to remind owners |
| C7 | An alert rule has one channel and no recipients | `Alerts`, `AddRule` | New tables for the channels and recipients of a rule. New operation to preview a rule on the last 30 days |
| C8 | The platform owner's login cannot read usage, but the page shows requests and cost | `Organizations` | A database function that returns only totals for each organization. Update the login table in [Database](../architecture/database.md#who-can-read-what) |
| C9 | A new organization cannot get a budget and models in the same step | `Organizations` | Add both to `createOrganization` |
| C10 | No operations or storage for the first setup link | `FirstSetup`, `FirstSetupCode`, `FirstSetupEmergency` | New table for setup links. New operations to open the link, create the owner and create the emergency account |
| C11 | No storage for ability tests, and no preview state for a model | `ModelDetail`, `AddModel` | New table `gateway.ability_tests`. Add the state `preview` to `gateway.deployments` |
| C12 | The yearly check knows roles, keys and models, but the page decides for each person, sometimes by another administrator | `AccessReview` | Group items by person, and allow another reviewer for one item. Job that suspends undecided people on the end date |
| C13 | No operations to back up now or compare two copies | `Backups` | New operations `createRelease` and `compareReleases`. Mark nightly, automatic and manual copies |
| C14 | No settings for email sign-in and required second step | `Settings` | Add both to `tenancy.organizations` |
| C15 | The state of emergency accounts is not visible to the website | `Settings` | An operation that returns only name, last use and second step. Platform owners only |
| C16 | One playground message goes to one model | `Playground` | Let `sendMessage` take two models, and store which one wrote each reply |
| C17 | The built-in test model has no connection type or approved location | [Ready to use](../build-order.md#ready-to-use) | Add the type `test_model` and a location that only exists in trial mode |
| C18 | No stored choice for "tell me by email" about release notes | `ReleaseNotes` | Add the choice to the person's account settings |
| C19 | The page says a route name cannot change later, but the API has an operation that changes a route | `AddRoute`, `changeRoute` | Remove the name from `changeRoute`. Other names for a route come in step 2.13 |
| C20 | The Playground shows a team that pays, but a saved chat has no team | `Playground`, `InvitePerson` | Add the team to `usage.playground_conversations`, inside the chat's project |
| C21 | Project settings offer "Save failed requests", which the database does not allow | `ProjectSettings` | Add `failed` to the ways a project saves prompts |

## Values this plan adds

The owner confirmed these on December 29, 2026. They are recorded in [Decisions](../decisions.md).

| Topic | Start value |
| --- | --- |
| Link to confirm an email address | Works for 24 hours |
| One access period before renewal | 10 minutes |
| Session without use | Ends after 12 hours |
| Longest session | 30 days |
| Rows in one page of results | 50, at most 200 |

## Questions for the owner

The owner accepted every proposed answer on December 29, 2026. They are recorded in [Decisions](../decisions.md).

| No. | Question | Answer |
| --- | --- | --- |
| Q1 | May Claude Code send changes to GitHub, or does the owner do that? | Claude Code makes a branch and a pull request for each step. The owner merges it |
| Q2 | Which cloud secret store comes first? | Azure Key Vault |
| Q3 | Does the trial start with made-up example data? | Only when asked, with one extra command |
| Q4 | Where is the list of models an organization may use? (C9) | In a new table. Deployments, projects and keys must stay inside it, and only the platform owner changes it |
| Q5 | Is the second step needed from everyone in a new organization? (C14) | Yes, from the start |

## Checklist

- [x] C1 to C5
- [x] C6 to C10
- [x] C11 to C21
- [x] Values confirmed and recorded
- [x] Questions answered and recorded
- [x] Table and operation counts updated in the documents: 74 tables, 209 operations
- [x] All design checks pass on PostgreSQL 18.7: 100 database checks, 33 API checks, 6 provider checks

## How each item was solved

| No. | Database | API |
| --- | --- | --- |
| C1 | `tenancy.projects.default_max_output_tokens`, start value 8,000 | Part of a project |
| C2 | New table `gateway.project_routes` | `listProjectRoutes`, `allowProjectRoute`, `removeProjectRoute`; `route_ids` when a project is created |
| C3 | `gateway.budgets.cheaper_route_from_percent`, start value 80 | Part of a budget |
| C4 | `signature` and `signing_key_name` on `ops.settings_releases` | The signature is for the Gateway and is never shown |
| C5 | `tenancy.invitations.team_id`, inside the invitation's project | Part of `createInvitation` |
| C6 | New table `usage.tag_rules`: optional, warning, or required from a date, for each project and environment | `listTagRules`, `createTagRule`, `changeTagRule`, `removeTagRule`, `previewTagRule`, `remindTagOwners` |
| C7 | New tables `ops.alert_rule_channels` and `ops.alert_rule_recipients`; the single channel is removed from a rule | Channels and recipients are part of a rule; `previewAlertRule` |
| C8 | Function `ops.organization_totals`, for the platform owner's login only | `listOrganizationTotals` |
| C9 | New table `gateway.organization_models`; deployments, project models and key models must stay inside it | `createOrganization` takes a budget and models; `listOrganizationModels`, `replaceOrganizationModels`, `listAllowedModels` |
| C10 | New table `identity.setup_links`: one open link, one hour at most | `openSetupLink`, `createFirstOwner`, `createEmergencyAccount` |
| C11 | New table `gateway.ability_tests`; state `preview` for a deployment | `listAbilityTests`, `testAbilities` |
| C12 | Items name their person and can name another reviewer; nobody decides about themselves. The job `access_review_close` suspends people still undecided | `listReviewItems` by person, `assignOtherReviewer` |
| C13 | `kind` on `ops.settings_releases`: automatic, nightly or manual | `createRelease`, `compareReleases` |
| C14 | `allow_email_sign_in` and `require_second_factor` on `tenancy.organizations`, both on at the start | Part of the organization |
| C15 | Function `ops.emergency_accounts`: name, last use and second step only | `listEmergencyAccounts` |
| C16 | `model_name` on each Playground reply | `sendMessage` takes one or two models |
| C17 | Connection type `test_model`, locations marked `trial_only`, and `is_trial` on the region. All three work only in trial mode | Nothing new |
| C18 | `identity.users.release_notes_email`, off at the start | Part of `changeMe` |
| C19 | Nothing | `changeRoute` no longer takes a name |
| C20 | `usage.playground_conversations.team_id`, inside the chat's project | Part of a conversation |
| C21 | `failed` added to `tenancy.projects.content_logging` | Part of a project |
