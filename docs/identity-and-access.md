# Identity and access

## Sign-in, sessions and tokens

The sign-in page offers exactly two choices: **Sign in with Microsoft** for company accounts, or **Email and password** with a sign-up page.

### Microsoft company sign-in

- OpenID Connect authorization code flow with PKCE, handled on our server. The state, the nonce and the PKCE secret wait in Valkey for 10 minutes, tied to the browser that left by a cookie of their own, and each works once
- Accept only tenants that an active organization approved, and check the ID token completely: signature with Microsoft's published keys (RS256 only), issuer exactly `https://login.microsoftonline.com/{tid}/v2.0` for the token's own tenant, audience, nonce and times ([Microsoft guidance](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens))
- Identify people by tenant ID plus object ID, never by email. The same address with another object ID is another person
- Map Entra app roles to gateway roles, for the whole organization only. At every sign-in they follow Entra: added, and removed once Entra no longer gives them. Roles given in this product are never removed this way
- Create the user on first sign-in when the organization allows it; otherwise the person links Microsoft to their account first. SCIM to remove access when they leave comes later
- Microsoft's own second step counts when its token says so (`amr` contains `mfa`). Otherwise someone with an app here enters a code after Microsoft, and an administrator without one is held at "set up your second step"
- Let a company require Microsoft sign-in for its own email domains, once proved with a DNS record. Platform owners keep their password
- Approve a tenant only by signing in from it, so its ID comes from Microsoft's checked token and is never typed in
- Let several organizations add a domain, but only one prove it: the first to prove it keeps it, and the others' unproved claims are removed
- Microsoft has one worldwide sign-in address. A region may call it only if its region file lists it in `sign_in_hosts`, and only who a person is goes there

### Email and password

- Any email address works, including Gmail; the password is created in our app
- Sign-up, email verification, forgot password, reset password. A password link works once, for 30 minutes. A link to confirm an email address works for 24 hours
- At least 15 characters if the password is the only factor, or 8 with a second factor; no forced symbols or regular expiry (NIST SP 800-63B-4)
- Reject breached passwords, using a list kept inside the product (the 100,000 most used passwords from the UK NCSC, through SecLists), and passwords made of the person's own email or name; store with Argon2id ([OWASP guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html))
- Authenticator app, mandatory for administrators; passkeys follow in release 2. See [The second step](#the-second-step)
- Rate limits, temporary lockout, bot protection that runs inside the region, new-device alerts. Start values: from the 3rd wrong password within 15 minutes each answer waits a second longer, the 10th locks the account for 15 minutes, and 50 from one IP address lock that address. Unknown addresses are counted the same way, and a password reset still works while locked. Each try is counted before its password is checked, so tries sent at the same moment cannot get past the lock
- The same answer and the same delay whether or not an account exists, also for many tries at once: the password check holds no lock, and every wrong try writes the same audit entry. Sign-up and "forgot password" always say "check your email"
- Each sign-up for an address that is not confirmed yet gets its own link, and the link that confirms the address decides the password. So whoever signs up first with someone else's address cannot choose the owner's password
- New sign-ups wait for an invitation or approval and get no model access until added to a project

### One person, both methods

- Never link accounts just because the emails match; the user links them from Settings while signed in
- Keep at least two emergency administrator accounts outside Microsoft sign-in, with an alert on every use

### Sessions and refresh tokens

- The browser holds only two secure, HttpOnly cookies, with no tokens in browser storage. `__Host-session` gives access for 10 minutes. `__Secure-refresh` holds the renewal token; the browser sends it only to `/api/v1/auth/refresh`, and never from another website (SameSite=Strict)
- Access tokens last 10 minutes, and every signed-in request also checks that its session is still open, so a session ended elsewhere is refused at once
- Each refresh token works once; reuse of an old one more than 10 seconds later cancels the whole session family ([RFC 9700](https://www.rfc-editor.org/info/rfc9700/)). Within 10 seconds, for example from a second tab, it is refused with 409 and changes nothing, because that tab already has the new cookies
- Sessions end after 12 hours without use, and after 30 days in any case (`SESSION_IDLE_HOURS`, `SESSION_MAX_DAYS`). Every renewal leaves an audit entry
- Changes (POST, PUT, PATCH, DELETE) are accepted only when their `Origin` is the website's own address. One without an `Origin` is refused too
- Users see their devices, named from the browser's description such as "Firefox · Windows", and can sign out of any of them, or of all of them including this one. A password change ends every other session
- Ask for the second factor again before saving credentials, creating keys or restoring backups: every operation marked `x-second-factor` in the API file, when the last code in this session is more than 10 minutes old

### The second step

- An authenticator app (TOTP, RFC 6238: 6 digits every 30 seconds). Its secret is encrypted with a key from the region's secret store; the database holds only the encrypted secret and the key's version
- A new app works only after its first code. The first app comes with ten recovery codes, each usable once, stored as fingerprints
- A code is accepted for its own 30 seconds and one step either side, but never for a step already used, so the same code never works twice, also when sent twice at the same moment
- With an app, sign-in stops after the password: a cookie of its own (`__Host-second-step`, 5 minutes) waits for the code. Wrong codes are slowed down and locked like wrong passwords
- Who must have one: platform owners, administrators (organization, security, finance and project admins), and members of an organization that asks for it, which every organization does at the start. Until they add one, they may only add it, see their profile and devices, and sign out
- The last second step cannot be removed by someone who must have one, or while the password is shorter than 15 characters. That length is noted each time the password is set or used

### Applications calling the API

- The API accepts short-lived signed tokens (JWT) from an approved issuer
- Support short-lived tokens from Entra and other workload identities, plus our own API keys for simpler clients
- API keys are shown once, stored hashed, and limited by project, model, rate, budget, IP address and expiry
- Service accounts belong to a project, so they survive staff changes, and they can never sign in to the admin pages
- A workload identity names the token issuer and subject that act as one service account. The token's audience is
  always the organization's own, `<PUBLIC_URL>/organizations/<organization_id>`, so a token for one organization never
  works for another, and nobody can claim another organization's workload or learn that it is used
- The issuer is written as `https://`, without a port, at a public name in the region file's `token_issuer_hosts`,
  which starts empty: only the issuer's signing keys are fetched from there, never a prompt or usage. A name inside
  the copy's own network, or a bare IP address, is refused, also in the region file. Tokens are checked from step 1.18
- Removing a service account ends its workload identities at once

## Joining an organization

Only the platform owner creates organizations. This is the safer start and can be opened up later.

1. The platform owner creates an organization in a region and invites its first administrator.
2. That administrator invites people, or approves the company's Microsoft tenant so that its staff can join by signing in.
3. A person who signs up without an invitation gets an account that waits. It belongs to no organization and can use nothing.
4. An invitation works only for the email address it was sent to, once that address is verified. It expires after 7 days.

### The very first administrator

A new region starts with no accounts, so the first one is created on the server.

1. A command on the server creates a link that works once, for one hour: `docker compose exec control python -m llm_control.setup_link`. It refuses to run if a platform owner already exists, and a new link replaces an older one that was not used.
2. The person opens the link, sets a password and adds a second factor. Until then their account can do nothing else.
3. The product then asks for an emergency account, held by another trusted person, before anything else can be set up. That person gets a link, for 7 days, to choose a password, and then must add a second factor.
4. Every sign-in of an emergency account alerts every platform owner by email.

Setup finishes with one emergency account. The settings page (step 1.12) warns until there are two.

There is never a default password.

## Teams

A team is a group of people inside one project, with its own budget, limits and reports.

- **Budget:** a call must fit every budget it falls under: key, person, team, project and organization. The first one to run out stops it.
- **What counts for a team:** usage of the team's API keys, and playground use by its members.
- **People in several teams:** they choose the team in the playground. Applications using a signed token name the team, and the gateway checks the membership.
- **Reports:** members see the team's totals. A team lead also sees each member's usage. Usage without a team is shown as "No team", so totals still add up.
- **Who sets the budget:** organization admins and finance admins. A team lead can ask for more through an access request.
- **Moving on:** old usage stays with the team that used it, even when people change teams.

## Roles and access

Access follows a hierarchy of organization, project, team, then user or service account. The roles below are the starting proposal.

| Role | Can do | Traffic visible |
| --- | --- | --- |
| Platform owner | Everything, including creating organizations | All |
| Organization admin | Sign-in settings, users, credentials, routing, budgets, approvals, emergency stop | Whole organization |
| Security admin | Guardrails, audit log, investigations, emergency stop | Whole organization |
| Finance admin | Prices, budgets, chargeback | Whole organization, cost only |
| Project admin | Project members, keys, routes and limits within the organization cap; approve requests; stop own project | Own projects |
| Developer | Call models, use playgrounds, manage own keys | Own usage and assigned projects |
| Analyst | Read dashboards | Whole organization, no prompts or replies |
| Auditor | Read settings and the audit log | Whole organization, no prompts or replies |
| Service account | Call approved models only | None |
| Prompt reader | Read saved prompts and replies; an extra role held beside another one, always with an end date | None |

- Reading prompts and replies is a separate permission held only by the Prompt reader role. Every view needs a reason and is logged.
- Extra conditions can limit access by region, data classification, model cost or environment.
- The person who creates a credential cannot also approve its restore.

### What each role may do

The permission names that the API file gives each operation (`x-permission`), and the roles that hold them.
A test compares this table with the starting data, so the two never drift apart. Project admins and developers
hold their permissions only in their own projects. The platform owner holds its permissions in every
organization of the region, and `region.manage` for the region itself.

A role for one project counts only for the operations of projects, teams and service accounts, and there only in
its own projects. Anything of another project answers as if it did not exist. A new project is for the whole
organization, so a project role cannot create one. A project's owner is the person to contact and gets no role
from it: Project admin is given apart, like every other role.

| Permission | Platform owner | Organization admin | Security admin | Finance admin | Project admin | Developer | Analyst | Auditor | Service account | Prompt reader |
| --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `access_requests.create` | yes | yes |  |  | yes | yes |  |  |  |  |
| `access_requests.decide` | yes | yes |  |  | yes |  |  |  |  |  |
| `access_requests.read` | yes | yes |  |  | yes | yes |  | yes |  |  |
| `access_reviews.manage` | yes | yes | yes |  |  |  |  |  |  |  |
| `alerts.manage` | yes | yes | yes |  |  |  |  |  |  |  |
| `alerts.read` | yes | yes | yes |  | yes |  | yes | yes |  |  |
| `audit.read` | yes | yes | yes |  |  |  |  | yes |  |  |
| `budgets.manage` | yes | yes |  | yes |  |  |  |  |  |  |
| `budgets.read` | yes | yes |  | yes | yes | yes |  | yes |  |  |
| `cost.read` | yes | yes |  | yes | yes | yes | yes | yes |  |  |
| `credentials.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `keys.manage` | yes | yes |  |  | yes |  |  |  |  |  |
| `keys.manage_own` | yes | yes |  |  | yes | yes |  |  |  |  |
| `keys.read` | yes | yes | yes |  | yes |  |  | yes |  |  |
| `limits.manage` | yes | yes |  |  | yes |  |  |  |  |  |
| `limits.read` | yes | yes |  |  | yes | yes |  | yes |  |  |
| `members.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `members.read` | yes | yes | yes |  | yes |  |  | yes |  |  |
| `models.call` | yes | yes |  |  | yes | yes |  |  | yes |  |
| `models.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `models.read` | yes | yes | yes | yes | yes | yes | yes | yes |  |  |
| `organization.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `organization.read` | yes | yes | yes | yes | yes | yes | yes | yes |  |  |
| `playground.use` | yes | yes |  |  | yes | yes |  |  |  |  |
| `prices.manage` | yes |  |  | yes |  |  |  |  |  |  |
| `prices.read` | yes | yes |  | yes | yes | yes | yes | yes |  |  |
| `projects.manage` | yes | yes |  |  | yes |  |  |  |  |  |
| `projects.read` | yes | yes | yes | yes | yes | yes | yes | yes |  |  |
| `prompts.read` |  |  |  |  |  |  |  |  |  | yes |
| `providers.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `providers.read` | yes | yes | yes |  |  |  |  | yes |  |  |
| `region.manage` | yes |  |  |  |  |  |  |  |  |  |
| `routes.manage` | yes | yes |  |  | yes |  |  |  |  |  |
| `routes.read` | yes | yes | yes |  | yes | yes |  | yes |  |  |
| `service_accounts.manage` | yes | yes |  |  | yes |  |  |  |  |  |
| `settings.read` | yes | yes | yes |  |  |  |  | yes |  |  |
| `settings.restore` | yes | yes |  |  |  |  |  |  |  |  |
| `sign_in.manage` | yes | yes |  |  |  |  |  |  |  |  |
| `stops.manage` | yes | yes | yes |  | yes |  |  |  |  |  |
| `stops.read` | yes | yes | yes |  | yes | yes |  | yes |  |  |
| `usage.read` | yes | yes | yes |  | yes | yes | yes | yes |  |  |

Giving roles:

- Nobody gives a role with more rights than their own: by role, by invitation, or by linking a Microsoft role to it.
- Inviting asks for a recent code from the authenticator app, like giving a role, as an invitation gives a role too.
- The Prompt reader role is the one exception, because no other role holds `prompts.read`. An organization admin
  of that organization may give it to someone else, never to themselves, with a reason and an end date at most
  30 days ahead. A platform owner who is not such an admin there cannot: platform owners see totals, never prompts.
- An organization always keeps one organization admin whose role has no end date. The last one cannot be removed,
  suspended or lose the role, also not by Microsoft at sign-in.
- A role that ran out gives nothing, and can be given again.
- A project admin may see the names and email addresses of the organization's active people, to choose team
  members, and nothing more about them. The People page needs a role for the whole organization.
- A platform owner can suspend an organization and bring it back, each time with a reason and a fresh code.
  Brought back, its people have the access they had before.
