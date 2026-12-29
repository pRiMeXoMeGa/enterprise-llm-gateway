# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Every role uses the admin website about equally, and each person sees only the part their role allows:

- Platform owner: runs the whole installation and creates organizations.
- Organization admin: sign-in settings, people, provider credentials, routing, budgets, approvals, emergency stop.
- Security admin: guardrails, audit log, investigations, emergency stop.
- Finance admin: prices, budgets, chargeback (cost only, no prompts).
- Project admin: members, keys, routes and limits for their own projects; approves requests.
- Developer: calls models, uses the playgrounds, manages their own keys, reads the API guide.
- Analyst: reads dashboards for the whole organization, without prompts or replies.

Roles and access are defined in `docs/identity-and-access.md`.

## Product Purpose

One secure front door for every AI model a company uses (OpenAI, Claude, Azure, Amazon and self-hosted open models): a single API, two ways to sign in, and full control over access, cost and reliability. The admin website is where people set this up and see what happened.

Success: anyone can fork the repository and run it without outside accounts, then add their own AI providers, web address and email service as settings.

## Positioning

- **Free to fork, no outside accounts.** MIT licensed; every setting has a safe start value.
- **Numbers you can trust.** Exact money (reserve before the call, correct after), a request is counted separately from its attempts, and every figure comes from one formula in `docs/dashboard-formulas.md`.
- **Data stays in its region.** A full, separate copy per region (UAE first), with no fallback, log or email to another region.
- **Strict customer separation.** Every customer's data is kept apart and tested, and every change leaves an audit entry.

## Operating Context

Companies run it inside their own region. Admins configure models, keys, budgets, limits and access; developers connect applications through the API and the Python SDK; finance and analysts read cost, usage, latency, error and fallback dashboards. Monitoring and reporting never delay a model call.

## Capabilities and Constraints

- Release 1 features are listed in `docs/feature-list.md` (47 features over three releases); every page is specified in `docs/feature-specification.md`.
- Page designs for release 1 exist as editable drawings in `design/` and pictures in `diagrams/screens/`. Nothing is built yet.
- Decided stack: React, TypeScript, shadcn/ui and Recharts for the website (`web/admin`); Python 3.14 with FastAPI, PostgreSQL 18 and Valkey 9 behind it. See `docs/architecture/tech-stack.md`.
- Figure rules are binding: `docs/design-rules.md` and `docs/dashboard-formulas.md` (for example: show "No data" with no traffic, always show an Unattributed cost row, only measured percentiles, times in UTC converted once on display).
- Languages: no fixed text in page code; all text comes from language files. Layouts use start and end, not left and right, so pages can turn around for Arabic without a separate design (`docs/architecture/languages.md`).
- The region is always visible, and the menu shows only what a person may use.
- Never show secrets, prompts, internal endpoint names or developer notes to users.
- The visual look is decided and binding: details such as fonts and colors stay as drawn (`docs/decisions.md`). See "Look" and "Rules for every page" in `docs/screens.md`: shadcn/ui components, Recharts charts, Hanken Grotesk (Red Hat Mono for times and IDs, IBM Plex Sans Arabic for Arabic), near-black `#0A0D14` for text and main buttons, `#E6E8EC` and `#5B6270` for lines and quiet text, data colors blue `#2F4FE0`, teal `#0E9F95`, gold `#E9A100` and coral `#E4573D`, and a dark version with other color values rather than a second design. Style: quiet and clear, in the direction of Stripe and Vercel.

## Brand Commitments

Name: LLM Gateway. Voice: plain words and short sentences for people who are not experts, no internal names ("Slowest 5% take over 3.1 s" rather than "p95 latency"). Names of people and companies in examples are always made up.

## Evidence on Hand

- Product and design documents in `docs/`, diagrams in `diagrams/`, page drawings in `design/`.
- No real customers, testimonials, usage figures or prices. All figures in the drawings are made up; do not present them as real.

## Product Principles

1. Trust the numbers: every figure is exact, defined once, and honest about missing data.
2. Say what happens next: before a stop or a limit, show who is affected.
3. Each person sees only what their role allows.
4. Runs anywhere with nothing to sign up for.
5. Plain words over expert terms.

## Accessibility & Inclusion

WCAG 2.2 level AA: works with a keyboard only, with a screen reader and with enough contrast. Never use color alone; every state also has a word. Works on a phone. Supports right-to-left languages such as Arabic.
