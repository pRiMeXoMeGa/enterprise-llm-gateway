# Design corrections

The pages were drawn after the database and the API were designed. This list shows where they do not match yet. Step [1.01](release-1.md#101-bring-the-designs-into-agreement) solves all of them before any product code is written.

Checked on December 29, 2026 against `database/schema.sql`, `api/control.openapi.yaml` and the pages in `design/`.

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

## Values this plan adds

These are starting values. Confirm them with the owner in step 1.01, then record them in [Decisions](../decisions.md).

| Topic | Start value |
| --- | --- |
| Link to confirm an email address | Works for 24 hours |
| One access period before renewal | 10 minutes |
| Session without use | Ends after 12 hours |
| Longest session | 30 days |
| Rows in one page of results | 50, at most 200 |

## Questions for the owner

| No. | Question | Proposed answer |
| --- | --- | --- |
| Q1 | May Claude Code send changes to GitHub, or does the owner do that? | Claude Code makes a branch and a pull request for each step. The owner merges it |
| Q2 | Which cloud secret store comes first? | Azure Key Vault |
| Q3 | Does the trial start with made-up example data? | Only when asked, with one extra command |

## Checklist

- [ ] C1 to C5
- [ ] C6 to C10
- [ ] C11 to C19
- [ ] Values confirmed and recorded
- [ ] Questions answered and recorded
- [ ] Table and operation counts updated in the documents
- [ ] All design checks pass
