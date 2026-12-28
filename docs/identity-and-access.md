# Identity and access

## Sign-in, sessions and tokens

The sign-in page offers exactly two choices: **Sign in with Microsoft** for company accounts, or **Email and password** with a sign-up page.

### Microsoft company sign-in

- OpenID Connect authorization code flow with PKCE, handled on our server
- Accept only approved company tenants, and check the token's issuer against its tenant ID ([Microsoft guidance](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens))
- Identify people by tenant ID plus object ID, never by email
- Map Entra app roles to gateway roles
- Create the user on first sign-in, and use SCIM to remove access when they leave
- Let a company require Microsoft sign-in for its own email domains

### Email and password

- Any email address works, including Gmail; the password is created in our app
- Sign-up, email verification, forgot password, reset password
- At least 15 characters if the password is the only factor, or 8 with a second factor; no forced symbols or regular expiry (NIST SP 800-63B-4)
- Reject breached passwords; store with Argon2id ([OWASP guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html))
- Authenticator app or passkey, mandatory for administrators
- Rate limits, temporary lockout, bot protection, new-device alerts
- New sign-ups wait for an invitation or approval and get no model access until added to a project

### One person, both methods

- Never link accounts just because the emails match; the user links them from Settings while signed in
- Keep at least two emergency administrator accounts outside Microsoft sign-in, with an alert on every use

### Sessions and refresh tokens

- The browser holds only a secure, HttpOnly cookie, with no tokens in browser storage
- Access tokens last 5 to 15 minutes
- Each refresh token works once; reuse of an old one more than 10 seconds later cancels the whole session family ([RFC 9700](https://www.rfc-editor.org/info/rfc9700/))
- Sessions end after inactivity and at a fixed maximum age
- Users see their devices and can sign out of any or all of them
- Ask for the second factor again before viewing credentials, creating admin keys or restoring backups

### Applications calling the API

- The API accepts short-lived signed tokens (JWT) from an approved issuer
- Support short-lived tokens from Entra and other workload identities, plus our own API keys for simpler clients
- API keys are shown once, stored hashed, and limited by project, model, rate, budget, IP address and expiry
- Service accounts belong to a project, so they survive staff changes, and they can never sign in to the admin pages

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
