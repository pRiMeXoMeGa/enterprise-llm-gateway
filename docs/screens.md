# Screens

Designs for the most important pages of the admin website. They show layout and wording. People, companies and figures are made up.

## Rules for every page

- **One main action** per page, in the strongest color. Red is only for stopping something.
- **Plain words.** "Slowest 5% take over 3.1 s" instead of "p95 latency".
- **Say what happens next.** Before a stop or a limit, the page says who is affected.
- **Never color alone.** Every state also has a word.
- **The region is always visible,** beside the organization's name.
- **The menu shows only what a person may use.**
- **Works on a phone,** with a keyboard and with a screen reader.
- **Turns around for Arabic,** without a separate design.

## Look

| Part | Choice |
| --- | --- |
| Font | IBM Plex Sans, with a matching Arabic version |
| Main color | Deep teal, `#0A5F73` |
| Warning | Amber, with dark brown text |
| Stop and failure | Dark red, `#A3241A` |
| Background | Very light grey, with white panels |

## Joining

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

## Daily use

### Home

What needs a decision comes first, then the main numbers.

![Home page](../diagrams/screens/home.png)

### Requests

One row per request. Opening a row shows each try and how long it took.

![Request list with one request opened](../diagrams/screens/requests.png)

### Create an API key

The next page shows the key once.

![Form to create an API key](../diagrams/screens/create-api-key.png)

### Team

Budget, spending by person, and limits. Members who are not team leads see only the total.

![Team page with budget and spending](../diagrams/screens/team.png)

### Emergency stop

The effect is shown before the button is pressed.

![Emergency stop page](../diagrams/screens/emergency-stop.png)

## Arabic and phone

### Team page in Arabic

A preview of the direction only. A native speaker must check the words before Arabic is offered.

![Team page from right to left](../diagrams/screens/team-arabic.png)

### Home on a phone

![Home page on a phone](../diagrams/screens/home-phone.png)

## Still to design

These follow the same rules and are drawn just before they are built: dashboards, playground, people and roles, access requests, models and providers, prices, budgets list, alerts, audit log and settings.
