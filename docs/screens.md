# Screens

Designs for the pages of the first release. They show layout and wording. People, companies and figures are made up. Nothing here is built yet.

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

### Projects and teams

Cost, requests, success rate and budget of each project and its teams.

![Projects with their teams and budgets](../diagrams/screens/projects.png)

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

## Control

### Models and routes

A route is the name applications call. It lists the first model and the one that takes over. A model outside the region is shown, but cannot be used.

![Models with their health, and routes with fallbacks](../diagrams/screens/models.png)

### Provider accounts

A new secret is tested before it replaces the old one. Nobody can read a saved secret.

![Provider accounts with the form to change a secret](../diagrams/screens/provider-accounts.png)

### Prices

A price change needs a second person and never changes past costs. The calculator shows the cost of a day.

![Prices, a change that waits for approval, and the calculator](../diagrams/screens/prices.png)

### Budgets

Every budget from the organization down to a single key, and what happens at the limit.

![List of budgets with one opened](../diagrams/screens/budgets.png)

### Alerts

What is open, who is told about what, and what was closed.

![Open alerts, rules and closed alerts](../diagrams/screens/alerts.png)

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

## Arabic and phone

### Team page in Arabic

A preview of the direction only. A native speaker must check the words before Arabic is offered.

![Team page from right to left](../diagrams/screens/team-arabic.png)

### Overview on a phone

![Overview on a phone](../diagrams/screens/overview-phone.png)

## Still to design

- **Platform owner:** first setup of a region, and the list of organizations
- **Small forms:** invite a person, new project, add a model, add a route, and model abilities
- **Phone:** all pages except Overview

## Later releases

Pages for releases 2 and 3 are drawn when the first release is in use. The menu groups pages into sections with tabs, so there is room for them.
