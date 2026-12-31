# Screens

Designs for the pages of the first release. They show layout and wording. People, companies and figures are made up. Nothing here is built yet. The editable drawings are in [design](../design/README.md).

## Rules for every page

- **One main action** per page, in black. Red is only for stopping something.
- **Color belongs to the data.** Menus, buttons and frames stay black, white and grey.
- **A model keeps its color** on every page.
- **Plain words.** "Slowest 5% take over 3.1 s" instead of "p95 latency".
- **Say what happens next.** Before a stop or a limit, the page says who is affected.
- **Never color alone.** Every state also has a word.
- **The region is always visible,** at the top of the page.
- **The menu shows only what a person may use.**
- **Works on a phone,** with a keyboard and with a screen reader.
- **Turns around for Arabic,** without a separate design.

## Look

| Part | Choice |
| --- | --- |
| Components | shadcn/ui |
| Charts | Recharts |
| Font | Hanken Grotesk; Red Hat Mono for times and IDs; IBM Plex Sans Arabic for Arabic |
| Text and main buttons | Near black, `#0A0D14` |
| Lines and quiet text | `#E6E8EC` and `#5B6270` |
| Data colors | Blue `#2F4FE0`, teal `#0E9F95`, gold `#E9A100`, coral `#E4573D` |
| Dark version | Same pages with other color values, not a second design |

## Usage

### Overview

Pressing a number at the top changes the chart below it. "Where requests went" shows which teams sent requests, which models answered, and what the gateway stopped.

![Overview with a chart and the path of requests from teams to models](../diagrams/screens/overview.png)

### Overview in dark

![The same page in dark colors](../diagrams/screens/overview-dark.png)

### Requests

One row per request. Opening a row shows each try and how long it took.

![Request list with one request opened](../diagrams/screens/requests.png)

### Live health

The state of every model over the last 5 minutes. With few real calls, test calls decide.

![State of the models, events of the day and our own parts](../diagrams/screens/live-health.png)

### Errors

Why callers got no complete answer, and why a second model did not help. Blocked calls are not errors.

![Failures by reason, hour, model and cause](../diagrams/screens/errors.png)

### Latency

How long requests take, and in which step the time is spent.

![Time taken by hour, by step and by model](../diagrams/screens/latency.png)

### Fallback

How often the second model was needed, and how often it helped.

![Rescued and lost requests by hour and by route](../diagrams/screens/fallback.png)

### Cost

Spending by day and model, by team, and by type of token. The parts always add up to the total.

![Cost page for one month](../diagrams/screens/cost.png)

### Tag coverage

How many calls carry each tag. Before a tag becomes required, the page shows which keys would be refused.

![Coverage of each tag, and the form that makes a tag required](../diagrams/screens/tag-coverage.png)

### Playground

One message goes to two models, side by side.

![Two models answering the same message](../diagrams/screens/playground.png)

### Embeddings playground

Shows how close the meanings of several texts are.

![Four texts compared with each other](../diagrams/screens/embeddings.png)

### API guide

For developers. It is reached from the top of every page.

![Guide with the first call](../diagrams/screens/api-guide.png)

### Release notes

![Changes of the last three versions](../diagrams/screens/release-notes.png)

## Access

### People and roles

Roles are explained where they are chosen. Reading saved prompts is a separate right with an end date.

![List of people with the role of one person opened](../diagrams/screens/people.png)

### Invite a person

An invitation works only for its own address.

![Form to invite people](../diagrams/screens/invite-person.png)

### Yearly access check

For each person an administrator keeps or removes the access. Nobody decides about themselves.

![List of people with decisions to keep or remove](../diagrams/screens/access-review.png)

### Projects and teams

Cost, requests, success rate and budget of each project and its teams.

![Projects with their teams and budgets](../diagrams/screens/projects.png)

### New project and new team

Both forms show how much budget is still free.

![Form for a new project](../diagrams/screens/new-project.png)

![Form for a new team](../diagrams/screens/new-team.png)

### Project settings

Allowed routes, saving of prompts, and limits. Saving is off at the start.

![Settings of one project](../diagrams/screens/project-settings.png)

### Team

Budget, spending by person, and limits. Members who are not team leads see only the total. A team lead sees "Ask for a bigger budget" instead of "Change budget".

![Team page with budget and spending](../diagrams/screens/team.png)

### API keys

The page after this form shows the new key once.

![List of API keys with the form for a new one](../diagrams/screens/api-keys.png)

### Access requests

The person who decides sees the effect on the project before approving. Nobody can approve their own request.

![Request for a bigger budget and its effect](../diagrams/screens/access-requests.png)

### Ask for access

For a model, budget, limit or key. The access can end by itself.

![Form to ask for access to a model](../diagrams/screens/ask-for-access.png)

## Control

### Models and routes

A route is the name applications call. It lists the first model and the one that takes over. A model outside the region is shown, but cannot be used.

![Models with their health, and routes with fallbacks](../diagrams/screens/models.png)

### One model

What the model can do is tested, not only copied from the provider.

![Abilities, state, limits and users of one model](../diagrams/screens/model-detail.png)

### Add a model

New models start as a preview for chosen projects. A price is required.

![Test results, price and first users of a new model](../diagrams/screens/add-model.png)

### New route

Calls can be shared between models, and tries and waiting time are set here.

![Form for a new route](../diagrams/screens/add-route.png)

### Provider accounts

A new secret is tested before it replaces the old one. Nobody can read a saved secret.

![Provider accounts with the form to change a secret](../diagrams/screens/provider-accounts.png)

### Add a provider account

One test call shows whether answers come from the region.

![Form to add a provider account](../diagrams/screens/add-provider-account.png)

### Prices

A price change needs a second person and never changes past costs. The calculator shows the cost of a day.

![Prices, a change that waits for approval, and the calculator](../diagrams/screens/prices.png)

### Change a price

![Form to change a price](../diagrams/screens/change-price.png)

### Budgets

Every budget from the organization down to a single key, and what happens at the limit.

![List of budgets with one opened](../diagrams/screens/budgets.png)

### Alerts

What is open, who is told about what, and what was closed.

![Open alerts, rules and closed alerts](../diagrams/screens/alerts.png)

### New alert rule

![Form for a new alert rule](../diagrams/screens/add-alert-rule.png)

### Emergency stop

The effect is shown before the button is pressed.

![Emergency stop page](../diagrams/screens/emergency-stop.png)

### Audit log

Each entry shows the value before and after, and the reason.

![List of changes with one opened](../diagrams/screens/audit-log.png)

### Settings

The region is shown, but cannot be changed.

![Settings of the organization](../diagrams/screens/settings.png)

### Backups and checks

Going back to a backup shows what would change and needs a second person.

![Backups, preview of a restore, and checks of the settings](../diagrams/screens/backups.png)

## Signing in

### Sign in

Exactly two ways: Microsoft, or email and password. The page names the region.

![Sign-in page](../diagrams/screens/sign-in.png)

### Second step

![Page that asks for the six-digit code](../diagrams/screens/second-step.png)

### Create an account

After sending the form, the page always says "Check your email", whether or not the address has an account.

![Sign-up page](../diagrams/screens/create-account.png)

### Waiting for an invitation

Shown to a person who has an account but belongs to no organization.

![Page that explains an invitation is needed](../diagrams/screens/waiting-for-invitation.png)

### Forgot password

The answer is the same whether or not the address has an account.

![Page that asks for the email address](../diagrams/screens/forgot-password.png)

![Page to choose a new password](../diagrams/screens/new-password.png)

### My account

Ways to sign in, second step, recovery codes and devices.

![Own account with a list of devices](../diagrams/screens/my-account.png)

## Platform owner

### First setup of a region

Three steps: own account, second step, emergency account. The link works once, for one hour. The second step shows a QR code and the same key as text, for people who cannot scan. Adding an app later, on the account page, looks the same.

![First step with name, email and password](../diagrams/screens/first-setup.png)

![Second step: a QR code to scan with the authenticator app, the same key to type, and the code field](../diagrams/screens/first-setup-code.png)

![Third step with the emergency account](../diagrams/screens/first-setup-emergency.png)

### Organizations

The platform owner sees usage and cost, but no prompts or replies.

![List of organizations with the form for a new one](../diagrams/screens/organizations.png)

## Arabic

### Team page in Arabic

A preview of the direction only. A native speaker must check the words before Arabic is offered.

![Team page from right to left](../diagrams/screens/team-arabic.png)

## Phone

Every page has a phone version, except the dark and Arabic previews. The rules are the same everywhere:

- Tables become lists, so nothing scrolls sideways except code
- Forms open as their own page
- The menu opens from the top right
- Buttons and text fields are at least 44 pixels high

### Overview on a phone

![Overview on a phone](../diagrams/screens/overview-phone.png)

### Usage pages on a phone

![Menu, Requests, Live health and Errors](../diagrams/screens/phone-usage-1.png)

![Latency, Fallback, Cost and Tag coverage](../diagrams/screens/phone-usage-2.png)

![Playground, Embeddings, API guide and Release notes](../diagrams/screens/phone-usage-3.png)

### Access pages on a phone

![People, Invite a person, Yearly check and Projects](../diagrams/screens/phone-access-1.png)

![New project, New team, Project settings and Team](../diagrams/screens/phone-access-2.png)

![API keys, Access requests and Ask for access](../diagrams/screens/phone-access-3.png)

### Control pages on a phone

![Models, One model, Add a model and New route](../diagrams/screens/phone-control-1.png)

![Provider accounts, Add an account, Prices and Change a price](../diagrams/screens/phone-control-2.png)

![Budgets, Alerts, New alert rule and Emergency stop](../diagrams/screens/phone-control-3.png)

![Audit log, Settings and Backups](../diagrams/screens/phone-control-4.png)

### Signing in on a phone

![Sign in, Second step, Create an account and Waiting](../diagrams/screens/phone-sign-in-1.png)

![Forgot password, New password and My account](../diagrams/screens/phone-sign-in-2.png)

### Platform owner on a phone

![First setup and Organizations](../diagrams/screens/phone-platform.png)

## Later releases

Pages for releases 2 and 3 are drawn when the first release is in use. The menu groups pages into sections with tabs, so there is room for them.
