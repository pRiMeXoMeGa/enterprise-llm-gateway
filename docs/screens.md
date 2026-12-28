# Screens

Designs for the main pages of the admin website. They show layout and wording. People, companies and figures are made up. Nothing here is built yet.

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

## Daily use

### Overview

Pressing a number at the top changes the chart below it. "Where requests went" shows which teams sent requests, which models answered, and what the gateway stopped.

![Overview with a chart and the path of requests from teams to models](../diagrams/screens/overview.png)

### Overview in dark

![The same page in dark colors](../diagrams/screens/overview-dark.png)

### Requests

One row per request. Opening a row shows each try and how long it took.

![Request list with one request opened](../diagrams/screens/requests.png)

### Cost

Spending by day and model, by team, and by type of token. The parts always add up to the total.

![Cost page for one month](../diagrams/screens/cost.png)

### Models and routes

A route is the name applications call. It lists the first model and the one that takes over. A model outside the region is shown, but cannot be used.

![Models with their health, and routes with fallbacks](../diagrams/screens/models.png)

### API keys

The page after this form shows the new key once.

![List of API keys with the form for a new one](../diagrams/screens/api-keys.png)

### Team

Budget, spending by person, and limits. Members who are not team leads see only the total.

![Team page with budget and spending](../diagrams/screens/team.png)

### Access requests

The person who decides sees the effect on the project before approving.

![Request for a bigger budget and its effect](../diagrams/screens/access-requests.png)

### Playground

One message goes to two models, side by side.

![Two models answering the same message](../diagrams/screens/playground.png)

### Emergency stop

The effect is shown before the button is pressed.

![Emergency stop page](../diagrams/screens/emergency-stop.png)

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

## Arabic and phone

### Team page in Arabic

A preview of the direction only. A native speaker must check the words before Arabic is offered.

![Team page from right to left](../diagrams/screens/team-arabic.png)

### Overview on a phone

![Overview on a phone](../diagrams/screens/overview-phone.png)

## Still to design

People and roles, prices, budgets list, alerts, audit log, settings and the remaining dashboards. They follow the same rules.
