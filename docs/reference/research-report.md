# Enterprise LLM Gateway: Complete Feature and Sub-Feature Specification (Batch 1 Screens + Hidden + Enterprise Additions)

The reference gateway in these 16 screenshots already has a strong **routing and catalog core**: Category → Provider → Subscription → Account routing, live model discovery, pricing and capability catalogs, chat and embeddings playgrounds, and 36 monitoring/attribution/admin pages. What the screens do not show is the **identity, tenancy, policy and governance layer**, and that layer is what makes a gateway enterprise-grade. Build it first: two sign-in choices (Microsoft Entra ID SSO, and email + password with self-service sign-up), refresh-token rotation, RBAC/ABAC, virtual API keys, budgets, guardrails, tamper-evident audit and OpenTelemetry. Then build the rest of the screens on top of it.

## TL;DR

- **What you can build:** about 15 visible modules expand into roughly 300 features. Each is labelled **[V] Visible**, **[H] Hidden/implied** (backend the screen needs) or **[R] Recommended** enterprise addition. The 36 Monitoring/Attribution/Admin pages showed only menu names, so their contents below are proposals.
- **Authentication:** offer exactly two choices.
  - "Sign in with Microsoft": Entra ID OIDC authorization-code flow with PKCE. Validate the issuer against the token's `tid`, keep an allow-list of tenants, map app roles rather than raw groups, deprovision through SCIM, and handle CAE claims challenges.
  - "Email + password" with a sign-up page, following NIST SP 800-63B-4 (final July 2025): at least 15 characters if the password is the only factor and 8 with MFA, no composition rules, no forced rotation. Screen against a breached-password blocklist, hash with Argon2id (OWASP minimum m=19 MiB, t=2, p=1), and offer TOTP or passkey MFA.[1][2]
- **Build order:** every surveyed competitor ships the MVP items, so differentiation comes from governance depth, agent/MCP control and FinOps.
  - MVP: identity, tenancy, RBAC, virtual keys, the OpenAI-compatible proxy with retries/fallback/circuit breakers, token rate limits, cost tracking, audit log and OTel.
  - Phase 2: guardrails/DLP, semantic caching, budgets/chargeback, SCIM, SIEM and multi-region.
  - Phase 3: MCP/agent gateway, evaluations, anomaly ML and compliance automation.

---

## 1. How to read this spec

- **[V] Visible:** seen in the batch-1 screenshots as described.
- **[H] Hidden/implied:** a backend capability the visible screen cannot work without.
- **[R] Recommended:** an enterprise addition not evidenced in the screens.
- **Menu-only pages:** only the sidebar label was visible, so their contents are proposals marked **[R]**.
- This is an original functional specification. It describes behaviour only and does not copy the reference product's code, branding or UI assets.

---

## 2. Feature tree by visible module

### 2.1 Global shell
- **Environment badge** [V] (DEV)
  - Environment registry (dev/test/staging/prod) [H]
  - Prod banner and confirmations for destructive actions [R]
  - Config promotion between environments (§9) [R]
- **Collapsible sidebar** [V]
  - Menu filtered by permissions, with hidden pages also blocked server-side [H]
- **Breadcrumbs** [V]
  - Shareable deep links that encode filters and time range [H]
- **Command palette "Search screens" (Cmd+K)** [V]
  - Permission-aware screen index [H]
  - Search across keys, models, users, projects and request IDs [R]
  - RBAC-gated action commands such as "rotate key" [R]
- **Timezone selector (auto-detected)** [V]
  - Store in UTC, render in the user's timezone, persist the preference [H]
  - Org default timezone for reports and budget resets [R]
- **Notification bell** [V]
  - Notification service with per-user read state [H]
  - Sources: budget thresholds, key expiry, rotation due, provider outage, anomalies, approval requests [R]
  - Delivery: in-app, email, Teams/Slack, PagerDuty [R]
- **User avatar menu** [V]
  - Profile, linked sign-in methods, MFA devices, sessions, personal keys, org/project switcher [R]
- **Sign out** [V]
  - Server-side revocation of the session and refresh-token family [H]
  - Optional Entra single logout; "sign out of all devices" [R]

### 2.2 Overview (home)
- **Welcome header** [V]: name, role and current org/project [H]
- **Counters** [V]: Providers (7), Subscriptions (7), Accounts (7), Priced Models (14)
  - Permission-scoped aggregation API [H]
  - Health per counter, e.g. "2 accounts unhealthy" [R]
  - "Discovered but not priced: N" alert, because unpriced models break cost tracking [R]
- **Quick actions** [V]: Explorer, Chat Playground, Embeddings Playground, Models, Pricing, Model Caps, Documentation, Manage Credentials, Manage Pricing, Manage Capabilities, Ops Console
  - Each one gated by permission [H]
- **Latest backup cards** [V]: credential, pricing and capability backups, each with "View all"
  - Scheduled and on-demand snapshot service [H]
  - Credential backups must hold **vault references or envelope-encrypted blobs, never plaintext** [H]
  - Restore with diff preview, dry run and approval; integrity hash; retention policy [R]
- **Widgets** [R]: spend vs budget, p95 latency, error rate, top consumers, incidents, SLO burn.

### 2.3 Explorer (routing hierarchy browser)
- **Routing cascade: Category → Provider → Subscription → Account** [V]
  - Category (chat/embedding/TTS/STT/image) → provider → subscription (billing container) → account (credential + endpoint + region) [H]
  - Each account carries a vault secret reference, quota metadata and health state [H]
- **Tabs** [V]
  - *Account Deployments*: deployments configured on the account, e.g. Azure OpenAI deployment names
  - *Live Models*: the result of a live provider call
  - *Account Details*: endpoint, region and auth type, with secrets masked [H]
- **"Fetch live models" → `POST /models/list`** [V]
  - Provider adapters that call each vendor's list-models API; TTL cache; rate-limit protection [H]
  - The example showed Azure OpenAI with chat, embedding, TTS and transcription models [V]
  - Diff against the catalog: new or removed models, missing price or capability data [R]
- **Recommended** [R]: "Test connection" (latency and auth check), quota/TPM display, last rotation date and owner.

### 2.4 Chat Playground
- **Conversation list** [V]: create, rename, pin, delete
  - Encrypted per-user store under retention policy [H]
  - Read-only sharing with a project; JSON export [R]
- **Routing chip + "Edit routing"** [V]
  - Uses the same resolver as production traffic [H]
  - Can target a virtual-model alias [R]
- **Attachments** [V]: image, audio, document, plus paste for images
  - Size and type limits, malware scan, content sniffing [H]
  - Checked against Model Caps before sending [H]
  - DLP scan on documents [R]
- **Streaming toggle** [V]: SSE pass-through with time-to-first-token (TTFT) measured [H]
- **Sampling** [V]: temperature, top-p, max tokens, n, seed
  - Per-model validation and clamping [H]
- **Reasoning** [V]: effort, budget tokens (−1 = dynamic), enabled/auto
  - Normalised to each provider's native parameters [H]
  - Reasoning tokens metered separately [H]
- **Advanced sections** [V]: prompt caching, multimodal, penalties & logprobs, tools, response format, stop sequences, fallback, extra body
  - *Prompt caching*: cached tokens priced at the "cached $/M" rate [H]
  - *Tools*: JSON-schema validation [H]
  - *Response format*: server-side schema validation [H]
  - *Fallback*: evaluated by the production engine [H]
  - *Extra body*: raw pass-through that must be **admin-allow-listed**, because it can bypass guardrails [R]
- **Recommended** [R]: "View code" snippet, side-by-side model comparison, versioned prompt templates, per-run tokens/cost/latency/trace ID, inline guardrail verdicts.

### 2.5 Embeddings Playground
- **`/embedding/embeddings`** [V] with single, batch or tokenised inputs [V]
- **Routing**: category, provider, subscription and account [V]
- **Region prefix (e.g. "us.") + model picker with refresh** [V]
  - Bedrock-style cross-region profile handling [H]
  - Residency check, so EU projects cannot select a "us." profile [R]
- **Input type selector, including images, plus provider-specific parameters** [V]
- **"On unsupported media" policy (error: reject or fallback)** [V]
- **Fallback toggle with its own category/provider/subscription/account/prefix/model** [V]
  - Warn when the fallback uses a different dimension or vector space, because mixing them silently corrupts a vector index [R]
- **Run + Results** [V]: vectors, dimensions, usage, latency [H]
- **Recommended** [R]: similarity tester, batch upload, pre-run cost estimate.

### 2.6 Models (live discovery)
- **Live discovery across providers; filters for provider, subscription, account, type and pricing; search; refresh; Bedrock region scoping** [V]
- **Hidden** [H]: discovery scheduler, a registry with first-seen/last-seen timestamps, and joins to the pricing and capability catalogs
- **Recommended** [R]
  - Lifecycle states: preview, approved, deprecated, blocked
  - **Per-org/project model allow-lists**
  - Retirement alerts
  - Virtual aliases such as `chat-default` → a deployment, so applications are not hard-wired to one model

### 2.7 Pricing
- **Tabs: Pricing and Calculator; provider and mode filters; search** [V]
- **Columns** [V]: provider, model, mode (token), input $/M, output $/M, cached $/M, hourly $
- **Hidden** [H]
  - Versioned prices with effective dates, so historical cost uses the price in force at the time
  - Hourly pricing for provisioned capacity
  - The calculator shares the metering cost engine
- **Recommended** [R]
  - Columns for reasoning, cache-write, batch discount, audio/image units and regional prices
  - Contract overrides; currency; import with approval
  - **Unpriced-model guard.** LiteLLM's docs note that a model missing from its price list is costed at $0, so its budget never triggers; block or alert on unpriced models.[3]

### 2.8 Model Capabilities
- **Provider and mode filters; search; columns for context, max output, modalities (image, docs, tools) and reasoning (effort levels, always on)** [V]
- **Hidden** [H]: the registry drives request validation, e.g. rejecting images sent to text-only models and clamping max_tokens
- **Recommended** [R]
  - More fields: structured output, parallel tools, batch, audio, knowledge cutoff, regions, ZDR eligibility
  - Capability-based routing, e.g. "any approved model with vision and ≥128k context"

### 2.9 Monitoring section (24 pages; only names visible, contents proposed [R])

| Page | Proposed contents |
|---|---|
| Overview | Requests, tokens, cost, errors, p50/p95/p99, TTFT, SLO status |
| Trends | WoW/MoM curves, forecast |
| Providers | Volume, errors, latency, 429s, circuit state |
| Models | Usage, cost, latency, finish reasons |
| Fallback | Trigger rate, chains, success after fallback, causes |
| Errors | Taxonomy (4xx, 429, 5xx, timeout, guardrail), drill-down to traces |
| Users | Per-user usage/cost, inactive keys |
| Projects | Usage, budget burn, quota headroom |
| Streaming | TTFT, inter-chunk latency, mid-stream aborts, disconnects |
| Cost & Tokens | Input/output/cached/reasoning split |
| Processes | Pod health, queue depth, CPU/memory |
| Cost Dimensions | Pivot by tag (team, app, env, cost centre) |
| Latency | Percentiles by provider/model/region; gateway overhead vs upstream |
| Requests | Searchable log, replay in playground |
| Live Health | Synthetic probes per account |
| Activity | Live event tail |
| Subscriptions | Usage vs provider quota |
| Organizations | Per-org roll-ups |
| Regions | Traffic by region, residency compliance |
| Compare Providers | Cost, latency, quality side by side |
| Response Quality | Eval scores, feedback, refusals, schema failures |
| Feature Adoption | Tools, streaming, caching, reasoning, multimodal use |
| Complexity Impact | Latency/cost vs context size |
| HTTP Status | Status codes over time by route |

### 2.10 Attribution section (4 pages, proposed [R])
- **API Operations**: usage by endpoint and operation
- **Runs**: requests grouped by run/trace ID, e.g. one agent execution, with cost and latency per run
- **Agents**: per-agent identity, tool and model calls, cost and failures
- **Attribution Coverage**: share of traffic missing required tags, plus a list of untagged keys. This page decides whether chargeback can be trusted.

### 2.11 Admin section (8 pages, proposed [R])
- **Credentials**: vault references, rotation schedule, last used, owner, test, dual-key rotation
- **Pricing / Capabilities**: edit, approve, import, audit trail
- **Ops**: maintenance mode, cache flush, manual circuit control, config reload, feature flags, backup/restore
- **Audit Log**: tamper-evident, searchable, exportable (§7.4)
- **Traffic & Anomalies**: spikes, unusual tokens per request, new geographies, key abuse, denial-of-wallet
- **User Activity**: sign-ins, failures, MFA events, privilege changes, sessions
- **Cost Governance**: budgets, alerts, hard/soft caps, showback/chargeback

### 2.12 Missing modules required for enterprise [R]
- Sign-in, sign-up and recovery
- Org/project/team/user/group management; roles editor; per-org SSO configuration
- Virtual API keys and service accounts
- Routing policies and virtual models; rate-limit and quota policies
- Guardrail/DLP studio; prompt registry; batch jobs; MCP registry
- Alert rules; SIEM/log export; retention settings; developer portal

---

## 3. Authentication in depth

### 3.1 Sign-in page: exactly two choices
- **Button 1: "Sign in with Microsoft (company account)"**
- **Button 2: "Email and password"**, with "Create account" and "Forgot password" links
- **Home-realm discovery:** if the typed email's domain belongs to an org that **enforces SSO**, hide the password field and redirect to Microsoft.
- **"Gmail and password"** means *any* email address plus a password created in this app. It is not Google OIDC, which can be added later.

### 3.2 Option A: Microsoft Entra ID SSO (OIDC)
- **Protocol**
  - Authorization code + PKCE (S256), run server-side as a confidential client using a backend-for-frontend (BFF)
  - `state`/`nonce` checked; exact redirect-URI matching. RFC 9700 makes PKCE, exact redirect matching and dropping the implicit and password grants the baseline.[4]
  - Certificate or federated credential rather than a client secret
- **Single vs multi-tenant**
  - *Single-tenant*: a fixed issuer, `https://login.microsoftonline.com/{tenant-id}/v2.0`
  - *Multi-tenant*: the metadata publishes a templated issuer, `…/{tenantid}/v2.0`[5][6]
    - Microsoft's guidance: substitute the token's `tid`, check that `tid` is a GUID, and require an exact match with `iss`[7][8]
    - Then check `tid` against **your allow-list of onboarded tenants**. Without that check, any Entra tenant passes signature validation.[9][10][11]
  - Exclude personal Microsoft accounts
- **ID token validation:** JWKS signature (refresh on `kid` miss), `iss`, `aud`, `exp`/`nbf`, `nonce`, tenant allow-list. Use **`tid` + `oid`** as the immutable user key, never email or UPN.[12]
- **Claims → roles**
  - Prefer **Entra app roles** (`roles` claim)[13][14]
  - Plan for group overage. Microsoft omits the groups claim above **200 groups (JWT) or 150 (SAML)** and instead emits `_claim_names`/`_claim_sources` pointing to Graph. Never read a missing groups claim as "no groups".[15][16][17][13]
  - Per-org mapping: app role or group ID → gateway role + project scope
- **JIT provisioning:** create the user on first SSO login with the mapped default role. JIT cannot deprovision, so pair it with SCIM.[18]
- **SCIM 2.0**
  - `/scim/v2/Users` and `/Groups` with a per-org bearer token
  - Microsoft Learn's SCIM tutorial says Entra's synchronization "runs every 40 minutes" (approximately) for non-gallery apps. Unassigning, disabling or soft-deleting a user sends `PATCH active=false`.
  - On `active=false`, **immediately revoke sessions, refresh-token families and personal keys**, and alert the owners of the user's service accounts
  - Tolerate `"Replace"` capitalisation and `"False"` sent as a string; use provision-on-demand for urgent cases[19]
- **Conditional Access and CAE**
  - Entra enforces MFA, device and location policies at sign-in. The gateway should require `amr`/`acrs` claims for admin roles (step-up via authentication context).
  - CAE resources reject tokens with HTTP 401 `error="insufficient_claims"` plus a claims challenge. CAE-capable clients declare `cp1` and may receive access tokens of up to 28 hours; handle the challenge when calling Microsoft APIs.[20][21]
- **Single logout:** RP-initiated logout plus a front-channel logout URL that kills the local session
- **Onboarding wizard** [R]: tenant ID captured from a validated token, domain verification, optional SSO enforcement

### 3.3 Option B: Email + password with sign-up
- **Sign-up page**
  - Email, password (show/hide), name, terms
  - Invisible CAPTCHA/Turnstile; per-IP and per-email rate limits; disposable domains blocked
  - **Domain policy:** open, allow-listed domains, invitation-only or admin approval. The recommended enterprise default is invitation or approval, and new users get **no model access until assigned to a project**.
- **Email verification:** single-use token or code, stored hashed, expiring in about 24 hours; nothing works except "resend" until verified
- **Password policy (NIST SP 800-63B-4)**
  - Minimum **15 characters** as a single factor and **8** with mandatory MFA (recommended: require MFA and set 12 or more)[22][23]
  - Allow 64 or more characters, spaces and Unicode[23]
  - **No composition rules, no periodic expiry**; force a change only on evidence of compromise[22][24]
  - Blocklist check against common and breached passwords (e.g. the k-anonymity Pwned Passwords API), with the reason shown[25][1]
  - Allow password managers and paste; no hints or security questions[22][26]
- **Storage:** **Argon2id at m=19456 KiB, t=2, p=1** (OWASP minimum), tuned to about 100–500 ms; optional pepper in KMS; rehash on login when parameters change[2][27][28]
- **Forgot/reset**
  - Generic response to prevent account enumeration
  - Single-use, hashed token expiring in 15–60 minutes
  - On reset: revoke all sessions and send a notification
  - Require the MFA factor too, so a reset cannot bypass MFA
- **MFA**
  - TOTP with hashed recovery codes
  - **Passkeys/WebAuthn** as the preferred phishing-resistant factor
  - Mandatory for admins; org-level "require MFA" switch; avoid SMS as the only factor
- **Abuse protection:** throttling per account, IP and subnet; temporary lockout (e.g. 15 minutes after 10 failures) rather than permanent; credential-stuffing detection; new-device alerts
- **Account linking (same email on both methods)**
  - **Never auto-link on email match.** Link only from Settings ("Link Microsoft account") while signed in, or with admin approval.
  - When an org starts enforcing SSO for a verified domain, convert or disable password logins on the next sign-in, keeping the same user record so history and keys are preserved
- **SSO enforcement per org:** password sign-in blocked for verified domains, except break-glass accounts
- **Break-glass admins:** two or more local accounts excluded from SSO, protected by FIDO2 keys, with vaulted passwords, a high-severity alert on each use, and quarterly review

### 3.4 Shared hygiene [H/R]
- Uniform error messages and timing-safe comparisons
- Audit every sign-in, failure, MFA change and link/unlink
- Two-admin approval for "reset MFA" and "force sign-out"

---

## 4. Sessions and tokens

### 4.1 Browser sessions
- **BFF pattern:** the browser holds only an opaque cookie. OWASP says not to put tokens or session IDs in localStorage or sessionStorage.[29]
- **Cookie:** `__Host-session=…; Secure; HttpOnly; SameSite=Strict (Lax for the SSO return); Path=/`[30]
- **Timeouts (OWASP)**
  - Idle: 15–30 minutes for normal users, 2–5 minutes for high-value admin consoles, enforced server-side[31]
  - Absolute: 4–8 hours[32]
  - Rotate the session ID on login and on privilege change
- **CSRF:** SameSite plus a synchronizer or double-submit token, an `Origin`/`Sec-Fetch-Site` check, and no state changes on GET
- **Step-up:** re-prompt for MFA/passkey (or Entra authentication context) before viewing or rotating credentials, creating admin keys, changing SSO, exporting audit logs or restoring backups
- **Session management page:** device, IP, location, last active and method, with "revoke" and "revoke all others"

### 4.2 Access and refresh tokens (SPA/CLI clients of the admin API)
- **Access tokens:** 5–15 minutes, audience-restricted, minimal scopes
- **Refresh rotation with reuse detection (RFC 9700)**
  - Each refresh returns a new token and invalidates the old one; the server keeps the link between them[33]
  - On replay of an invalidated token, revoke the **active token and the whole family**[33][34]
  - Store `family_id`, `parent_id`, hash, `used_at` and `revoked_at`; allow a 1–5 second race grace window
  - Expire refresh tokens on inactivity and at an absolute maximum[4][34]
- **Sender-constraint:** DPoP (RFC 9449) or mTLS (RFC 8705) for privileged automation, as RFC 9700 recommends[35][36]
- **Revocation:** revocation endpoint; instant revocation on SCIM deactivation, password or MFA reset, or admin action; short-TTL denylist cache in the data plane

### 4.3 Machine access (data plane)
- **Virtual API keys**
  - Prefix + ≥128-bit random part, shown once, stored as an HMAC/SHA-256 hash, last four characters displayed
  - Scopes for endpoints, models/aliases and projects
  - RPM, TPM, concurrency, budget and expiry (default 90 days)
  - Overlap rotation and expiry reminders
  - Required owner, project and cost-centre tags
  - Secret-scanning patterns so leaked keys are auto-revoked [R]
- **Service accounts:** project-owned principals with no interactive login
- **Workload identity federation** [R]: short-lived OIDC tokens from Azure Managed Identity, AWS IAM, GCP, GitHub Actions or Kubernetes, mapped to a service account by `iss`/`sub`
- **Entra-issued API tokens** [R]: internal apps call the gateway with `aud` = the gateway's app ID URI and `roles` for permissions
- **Network controls:** mTLS, IP/CIDR allow-lists per key/project/org, private endpoints
- **Admin API tokens:** separate from inference keys, shorter-lived, step-up required to create

---

## 5. Authorization

### 5.1 Hierarchy and tenancy
- **Platform → Organization → Project → Team → User/Service account**
- `org_id` on every row, enforced in the query layer and with database row-level security
- Per-org envelope keys for payloads and credentials, enabling crypto-shredding on offboarding
- Per-tenant rate-limit, cache and vector namespaces, so **semantic-cache hits never cross tenants**

### 5.2 RBAC + ABAC
- RBAC handles coarse permissions. ABAC conditions, evaluated by a policy engine such as OPA or Cedar, refine them:
  - `model.tier in project.allowed_tiers`
  - `request.region == project.residency`
  - `data_classification <= model.approved_classification`
  - Time and IP conditions on admin actions; `env=prod` tags on keys
- **Per-model/provider policies:** allow/deny lists by org, project, team, key or role; virtual aliases; approval for restricted (expensive or non-EU) models

### 5.3 Proposed role and permission matrix

| Permission | Platform Owner | Org Admin | Security Admin | FinOps Admin | Project Admin | Developer | Analyst | Auditor | Service Account |
|---|---|---|---|---|---|---|---|---|---|
| Platform settings / orgs | ✅ | — | — | — | — | — | — | — | — |
| SSO, SCIM, domains | ✅ | ✅ | 👁 | — | — | — | — | 👁 | — |
| Users, roles, groups | ✅ | ✅ | 👁 | — | Project members | — | — | 👁 | — |
| Provider credentials | ✅ | ✅ (step-up) | 👁 meta | — | — | — | — | 👁 meta | — |
| Pricing & capabilities | ✅ | ✅ | — | ✅ pricing | — | — | 👁 | 👁 | — |
| Routing / virtual models | ✅ | ✅ | 👁 | — | ✅ project | 👁 | 👁 | 👁 | — |
| Guardrail / DLP policies | ✅ | ✅ | ✅ | — | Apply only | — | — | 👁 | — |
| Budgets & quotas | ✅ | ✅ | — | ✅ | Within org cap | 👁 | 👁 | 👁 | — |
| Create API keys | ✅ | ✅ | — | — | ✅ project | Own keys | — | — | — |
| Call inference | ✅ | ✅ | — | — | ✅ | ✅ | — | — | ✅ scoped |
| Playgrounds | ✅ | ✅ | ✅ | — | ✅ | ✅ | — | — | — |
| Dashboards | ✅ | ✅ | ✅ | ✅ | Project | Own/project | ✅ | ✅ | — |
| View payloads | Break-glass | Policy-gated | Investigations (logged) | — | Policy-gated | Own only | — | — | — |
| Audit log | ✅ | ✅ | ✅ | — | Project view | — | — | ✅ | — |
| Backups / Ops | ✅ | Restore w/ approval | — | — | — | — | — | 👁 | — |

✅ = full, 👁 = view, — = none. Enforce separation of duties: whoever creates a credential cannot also approve its restore or delete the audit trail.

---

## 6. Gateway core (data plane)

### 6.1 Unified API
- **OpenAI-compatible endpoints:** `/v1/chat/completions`, `/v1/responses`, `/v1/embeddings`, `/v1/audio/*`, `/v1/images/*`, `/v1/models`, `/v1/batches`, `/v1/files`; optional Anthropic `/v1/messages`
- **Adapters:** Azure OpenAI/Foundry, OpenAI, Anthropic, Bedrock, Vertex/Gemini, Mistral, Cohere, vLLM/Ollama. Each handles request/response translation, stream formats, error mapping into one schema and usage extraction.
- **Normalised usage:** input, output, cached-read, cache-write, reasoning, audio and image units

### 6.2 Routing and load balancing
- **Strategies:** priority, weighted, round-robin, least-latency, least-cost, least-busy, residency-aware, capability-based, sticky, metadata-conditional and canary/A-B
- **Virtual models** decouple apps from deployments
- **Quota-aware routing** away from accounts near their TPM limits. Envoy AI Gateway lists this as a post-1.0 goal.[37]

### 6.3 Resilience
- **Timeouts:** connect, TTFT and total, per model (reasoning models need longer)
- **Retries:** exponential backoff with **full jitter**, capped attempts and a retry budget of about 10–20% extra load
  - Only on 429, 408, 5xx and connection errors **before the first byte**
  - **Honour `Retry-After`** and provider rate headers; never retry 400/401/403 or guardrail blocks
- **Idempotency:** an `Idempotency-Key` header with a 24-hour result cache, so retries are never double-billed
- **Circuit breakers** per account, opened on failure count or rate, with half-open probes. Portkey documents `failure_threshold`, `failure_threshold_percentage`, a `cooldown_interval` with a 30-second minimum, and configurable failure status codes.[38]
- **Fallback chains:** ordered alternates conditioned on 429/5xx/timeout/content-filter/context-length, with `fallback_reason` and `attempt_n` recorded on the trace
- **Streaming and mid-stream failure**
  - Before the first token: retry or fall back transparently
  - **After tokens have been sent, you cannot switch models invisibly.** Emit a terminal SSE error event with a trace ID, mark the response partial and bill only delivered tokens.
  - Cancel upstream requests on client disconnect; send keep-alives for long reasoning streams
  - Streaming guardrails: windowed scanning, or buffer-then-release. Cloudflare's docs say its Guardrails cannot enforce on streamed output and its DLP buffers the stream.[39]

### 6.4 Rate limits, quotas, concurrency, queues
- RPM, TPM, concurrency and daily/monthly quotas at key, user, project, org, model and account level
- Pre-flight token estimation. Azure APIM's `llm-token-limit` precalculates prompt tokens and supports TPM plus hourly-to-yearly quotas on any counter key.[40][41]
- Sliding-window or token-bucket counters in Redis; `429` with `Retry-After` and `x-ratelimit-*` headers
- Priority queues (interactive ahead of batch), queue timeouts and load shedding

### 6.5 Caching
- **Exact cache:** a hash of the normalised request, with TTL, per-request opt-out and org/project scope
- **Semantic cache:** embedding plus vector lookup above a threshold, per-tenant namespace. Off by default for personalised or tool-calling prompts, and responses with PII are never cached. Azure APIM uses Redis/RediSearch via `llm-semantic-cache-lookup`/`-store`; Kong has an AI Semantic Cache plugin.[42][43][41]
- **Provider prompt caching:** pass cache-control hints through and price at the [V] "cached $/M" column

### 6.6 Batch
- Pass-through to provider batch APIs with discount pricing, job tracking and result retention

### 6.7 MCP and agent gateway (Phase 3)
- MCP server registry; per-role/project tool allow-lists; tool-level authorization; upstream credential injection; OAuth; tool-call audit and guardrails
- Envoy AI Gateway 1.0 multiplexes MCP servers, filters `tools/list` and forwards JWT claims.[44] TrueFoundry runs guardrails on MCP tool pre- and post-invoke.[45][46]
- Agent identities and run budgets feed the visible "Runs" and "Agents" pages

---

## 7. Security and governance

### 7.1 Secrets and encryption
- **Credentials** live in Key Vault/KMS/Vault; the database stores references only
  - Managed identity to Azure OpenAI where possible
  - Dual-key rotation; auto-rotation jobs; last-used tracking
- **Encryption:** TLS 1.2+ (1.3 preferred) including gateway→provider; AES-256 at rest; per-tenant data keys; HSM-backed roots; customer-managed keys for regulated tenants

### 7.2 Guardrails, DLP and prompt-injection defence
- **Input checks:** PII/PHI block/mask/redact-and-restore, secret detection, topic deny lists, injection/jailbreak classifiers, size limits
- **Output checks:** moderation, PII leakage, JSON-schema validation, URL/code safety, grounding
- **Engines:** regex/NER, Azure AI Content Safety/Prompt Shields, Bedrock Guardrails, Llama Guard or webhooks. Run cheap checks before LLM judges.[47]
- **Modes:** block, audit or redact, attached per org, project, key or route, with a dry-run mode for tuning
- **OWASP Top 10 for LLM Applications 2025 mapping**
  - LLM01 Prompt Injection: classifiers, spotlighting of untrusted content, tool allow-lists[48]
  - LLM02 Sensitive Information Disclosure: DLP
  - LLM05 Improper Output Handling: output validation
  - LLM06 Excessive Agency: MCP tool authorization
  - LLM07 System Prompt Leakage: no secrets in prompts
  - LLM10 Unbounded Consumption: limits, budgets, max_tokens caps[49]

### 7.3 Residency, retention, logging
- Region pinning per org/project, enforced by the router and shown on the "Regions" page
- **Payload logging modes:** off (metadata only), sampled, full, or redacted. Viewing payloads is a separate, audited permission; regulated projects default to metadata only.
- Retention per data class, legal hold, GDPR erasure/export, and ZDR routing to eligible provider endpoints

### 7.4 Audit logging
- Covers admin actions, auth events, key lifecycle, policy changes, payload views and break-glass use, with actor, IP, scope, before/after diff and request ID
- **Tamper evidence:** append-only store with hash chaining and periodic anchoring of the chain head to WORM storage
- **SIEM export:** Sentinel, Splunk or Elastic via syslog/CEF, OTLP logs or webhooks/S3

### 7.5 Compliance mapping

| Framework | Gateway contribution |
|---|---|
| SOC 2 | Access control, audit, change management, encryption, incident evidence |
| ISO/IEC 27001 | Access, crypto, logging, supplier (LLM provider) controls |
| ISO/IEC 42001 | AI inventory (model registry), risk controls (guardrails), monitoring (evals), policies |
| GDPR | Minimisation (logging modes), residency, erasure, provider DPAs |
| HIPAA | PHI redaction, BAA-covered providers only, audit |
| EU AI Act | GPAI obligations since 2 Aug 2025 and Art. 50 transparency since 2 Aug 2026. The Digital Omnibus (Reg. (EU) 2026/1744, in force 27 Jul 2026) moved Annex III high-risk duties to 2 Dec 2027 and Annex I to 2 Aug 2028.[50][51][52] The gateway supplies deployer logs, inventory and transparency evidence. |
| OWASP LLM Top 10 2025 | §7.2 (OWASP also published an Agentic Top 10 in Dec 2025)[53] |

---

## 8. Observability

### 8.1 OpenTelemetry GenAI conventions
- One span per request, with child spans per upstream attempt so retries and fallbacks are visible
- Attributes: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens`/`output_tokens`, plus cache/reasoning attributes[54]
- Metrics: `gen_ai.client.token.usage` and `gen_ai.client.operation.duration` histograms, plus streaming time-to-first-chunk[55][56]
- **Status caution:** all GenAI conventions are still *Development*. The semantic-conventions-genai main branch replaced `gen_ai.client.token.usage` with per-type token counters (PR 374, Sept 2026) and renamed the streaming metrics (PR 521, Oct 2026), and both changes were untagged as of Oct 2026. **Pin a version and keep a mapping layer.**[54][57]
- Message-content capture is opt-in and must respect the §7.3 logging modes[54]
- Gateway attributes: `gw.org_id`, `gw.project_id`, `gw.key_id`, `gw.route`, `gw.fallback_reason`, `gw.cache_hit`, `gw.guardrail_verdict`, `gw.cost_usd`

### 8.2 Metrics, SLOs, anomalies
- **Golden signals:** RPS, error classes, p50/p95/p99, **TTFT**, inter-token latency, tokens/s, gateway overhead (target <10–20 ms p95), cache hit rate, fallback rate, 429 rate, circuit state
- **SLOs:** e.g. 99.9% availability and per-model TTFT p95 targets, with multi-window burn-rate alerts to Teams/Slack/PagerDuty
- **Anomalies:** seasonal baselines per key; alerts on 2× deviation, new geographies, output-length growth (agent loops) and guardrail-block spikes

### 8.3 Response quality
- Feedback API linked to the trace ID
- LLM-as-judge, groundedness, schema validity and refusal metrics, feeding the "Response Quality" and "Compare Providers" pages

### 8.4 Cost attribution and FinOps
- Cost = Σ(tokens by type × the price version in force) + hourly amortisation
- Required key tags: org, project, team, cost centre, environment, app, agent. "Attribution Coverage" measures completeness.
- **Budgets** per org, project, team, key, user or model; daily, weekly or monthly; alerts at 50/80/100%; hard stop or downgrade to a cheaper model. LiteLLM calls the downgrade "budget fallbacks".[58][59]
- **Showback/chargeback:** monthly statements per cost centre, with CSV/Parquet/FOCUS-style exports

---

## 9. Reliability and operations

- **High availability:** stateless data-plane replicas across zones. Key and policy caches mean a control-plane outage does not stop inference.
- **Multi-region:** active-active per geography, residency-pinned routing, key revocation propagated within seconds
- **Disaster recovery:** RPO ≤ 15 minutes and RTO ≤ 1 hour for the control plane (PITR, cross-region replicas); restore drills twice a year
- **Config as code:** every provider, account, route, price, capability, policy and budget versioned with diff and rollback, plus YAML export, GitOps and a Terraform provider. This generalises the [V] backup cards.
- **Environment promotion:** dev → staging → prod with approvals and drift detection; secrets remapped per environment, never copied
- **CI/CD:** contract and replay tests per adapter, SAST/DAST, SBOM, signed images, canary deploys with SLO-based rollback
- **Health checks:** liveness/readiness endpoints, synthetic probes per account ("Live Health"), dependency checks
- **Load testing:** k6/Locust against mock providers to measure overhead; streaming soak tests; chaos tests (429 storms, slow TTFT, mid-stream resets)

---

## 10. Competitive comparison

### 10.1 Vendor capability snapshot (official docs unless flagged)

| Capability | LiteLLM | Portkey | Kong AI GW | Cloudflare | Azure APIM | Databricks | Envoy AI GW | TrueFoundry | OpenRouter |
|---|---|---|---|---|---|---|---|---|---|
| Unified API | ✅ | ✅ | ✅ AI Proxy | ✅ | ✅ | ✅ | ✅ 16 providers[60] | ✅ | ✅ |
| LB / fallback | ✅ OSS | ✅ + conditional | ✅ Proxy Advanced (licensed)[61] | ✅ dynamic routes | ✅ pools + breaker | ✅ fallbacks, split | ✅ | ✅ weight/latency/priority | ✅ health-aware |
| Keys / budgets | Keys, teams OSS; per-model budgets Ent.[62] | ✅ | Token/cost limits (licensed) | Spend limits | Token limits/quotas | Per user/group/SP limits | Token QuotaPolicy | ✅ enforce/audit | Per key/workspace |
| Guardrails / PII | Ent. integrations | ✅ 50+ | ✅ PII Sanitizer (licensed) | Llama Guard + DLP | Content safety | Safety + PII | None listed (3rd-party)[63] | ✅ incl. MCP | Policy only |
| Semantic cache | ✅ | ✅ | ✅ (licensed) | Exact-match only[39] | ✅ Redis | — | — | ✅ | — |
| SSO / RBAC / SCIM | SSO free ≤5 users; RBAC/SCIM/audit Ent.[62] | ✅ Ent. | Kong platform | CF account | Entra-native | Unity Catalog | Envoy SecurityPolicy | ✅ | Ent. SSO + SCIM |
| MCP / agents | ✅ MCP + A2A | ✅ | ✅ MCP Proxy | — | ✅ MCP + A2A | ✅ | ✅ strong | ✅ | Data MCP only |
| OTel | Callbacks | ✅ | ✅ | Logpush | App Insights | MLflow | ✅ + OpenInference | ✅ | OTLP Broadcast |
| Deployment | Self-host/cloud | SaaS/self-host | Self-host/Konnect | Edge SaaS | Azure PaaS | Databricks | K8s | SaaS/hybrid/VPC/on-prem | SaaS only (US/EU APIs) |

**Status notes (verify before contracting):**
- Portkey's docs are now branded "Prisma AIRS AI Gateway". Palo Alto Networks' FY2026 10-K states that it completed its acquisition of Portkey on May 29, 2026, for $117 million, and Portkey now serves as the AI Gateway for Prisma AIRS.
- Databricks' gateway was renamed *Unity AI Gateway*. Databricks announced it as generally available in August 2026 (the Azure changelog entry is dated Aug 5, 2026), and some guides say the name has since been shortened to "Unity Gateway".
- Envoy AI Gateway reached v1.0. Its project README states "Envoy AI Gateway is now Agent Router, an Agentic AI Foundation project". The rename happened in September 2026, with the same code, CRDs and CLI.
- TrueFoundry's official pricing shows Pro at $25/user/month, while older pages still show $499 and up.[64][65][66] Its managed injection/PII guardrails work only on the TrueFoundry-hosted gateway.[67]
- OpenRouter's FAQ lists a 5.5% fee ($0.80 minimum) on card credit purchases and 5% on crypto. BYOK usage is fee-free up to $25,000/month and 5% above that. The 8% Business-tier rate comes only from third parties.
- Cloudflare Unified Billing adds a 5% credit fee and gained opt-in ZDR in Nov 2025.[68][69]

### 10.2 Standard vs differentiator
- **Table stakes:** OpenAI-compatible API, adapters, retries/fallback, load balancing, token limits, cost logging, keys, a dashboard
- **Common enterprise tier:** SSO/RBAC, audit, budgets, guardrails/PII, semantic cache, OTel
- **2026 differentiators:** MCP/agent governance, hard-cap FinOps with chargeback, residency-aware routing, quality-aware routing, tamper-evident audit, air-gapped deployment, attribution coverage

### 10.3 Reference gateway: strengths and gaps (visible screens only)
- **Strengths [V]**
  - Explicit four-level routing hierarchy
  - Live discovery with region scoping
  - Cached and hourly pricing
  - Reasoning-aware capability catalog
  - Embedding fallback and unsupported-media policy
  - Config backups
  - Unusually broad monitoring taxonomy, including Attribution Coverage, Complexity Impact and Feature Adoption
- **Gaps (not seen; may appear in later batches)**
  - Login/sign-up and SSO configuration
  - User/org/project management and an RBAC editor
  - Virtual keys
  - Routing-policy editor
  - Rate-limit/budget editors (only "Cost Governance" appears as a menu name)
  - Guardrail studio and cache settings
  - MCP registry
  - Alert builder
  - SIEM/OTel export
  - Retention/residency settings
  - Approval workflows
  - Developer portal

---

## 11. Prioritised development backlog

### 11.1 MVP (≈ 3–4 months, 4–6 engineers)

| # | Epic | Key deliverables | Depends on |
|---|---|---|---|
| M1 | Tenancy | Org/Project/User/ServiceAccount, `org_id` isolation, RLS | — |
| M2 | Email + password | Sign-up, verification, NIST-4 policy, breach check, Argon2id, reset, TOTP, lockout, invite/approval | M1 |
| M3 | Entra SSO | OIDC+PKCE, issuer/tenant validation, allow-list, app-role mapping, JIT, SSO enforcement, break-glass | M1 |
| M4 | Sessions & tokens | BFF cookies, timeouts, CSRF, refresh rotation + reuse detection, session list | M2, M3 |
| M5 | RBAC | §5.3 matrix, permission-aware UI, step-up | M4 |
| M6 | Credential vault | KMS references, masking, test connection, rotation metadata | M1 |
| M7 | Provider catalog | Hierarchy, Explorer, live discovery, Models page | M6 |
| M8 | Pricing & caps | Versioned prices, calculator, capability registry, unpriced guard | M7 |
| M9 | Proxy core | OpenAI-compatible chat/embeddings, streaming, 5 adapters | M7 |
| M10 | Resilience | Timeouts, jittered retries, Retry-After, breakers, fallback, idempotency | M9 |
| M11 | Virtual keys | Hashed, scoped, expiring keys; RPM/TPM/concurrency; IP allow-list | M5, M9 |
| M12 | Metering | Usage records, cost engine, core monitoring pages | M8, M9 |
| M13 | Audit | Hash-chained audit, viewer, export | M5 |
| M14 | OTel | Pinned GenAI semconv spans/metrics, OTLP | M9 |
| M15 | Playgrounds | Chat + Embeddings on the production path | M9, M10 |
| M16 | Backups | Encrypted snapshots, diff-and-approve restore | M6–M8 |

### 11.2 Phase 2 (≈ months 4–8)

| # | Epic | Depends on |
|---|---|---|
| P2-1 | SCIM with instant revocation | M3, M4 |
| P2-2 | Passkeys, org "require MFA", Entra auth-context step-up | M2–M4 |
| P2-3 | Budgets, caps, budget fallback, chargeback, Cost Governance | M12 |
| P2-4 | Guardrails/DLP studio with dry-run | M9 |
| P2-5 | Exact + semantic cache, prompt-cache pricing | M8, M9 |
| P2-6 | Routing-policy editor and virtual models | M10 |
| P2-7 | Full Monitoring/Attribution pages, anomaly and SLO alerts | M12, M14 |
| P2-8 | SIEM export, logging modes, retention, legal hold | M13 |
| P2-9 | Workload identity, mTLS, private endpoints | M11 |
| P2-10 | Multi-region, DR, GitOps, environment promotion | M16 |
| P2-11 | Batch API and priority queues | M9 |

### 11.3 Phase 3 (≈ months 8–14)

| # | Epic | Depends on |
|---|---|---|
| P3-1 | MCP/agent gateway (registry, tool authZ, tool guardrails, agent budgets) | P2-4, M11 |
| P3-2 | Evals, feedback, quality-aware routing | P2-7 |
| P3-3 | ML anomaly detection (denial-of-wallet, loops, key abuse) | P2-7 |
| P3-4 | ABAC engine (OPA/Cedar), classification-aware routing | M5, P2-6 |
| P3-5 | Customer-managed keys, crypto-shredding | M6 |
| P3-6 | Compliance evidence packs (SOC 2, ISO 27001/42001, EU AI Act) | M13, P2-8 |
| P3-7 | Developer portal | M11, P2-3 |
| P3-8 | Prompt registry with approvals | M15 |

---

## 12. Suggested architecture and data model

### 12.1 Architecture
- **Edge:** WAF/DDoS, TLS, bot protection on auth pages
- **Auth service:** Entra OIDC relying party, password/MFA service, BFF sessions, token service with refresh families, SCIM endpoint
- **Control plane:** orgs/RBAC, catalog (providers, accounts, models, prices, capabilities), policies (routing, limits, budgets, guardrails), audit, backups, notifications
- **Data plane (stateless; Go/Rust/Envoy):**
  - Pipeline: key auth → policy → rate/budget check → cache → input guardrails → router → adapter (retry/breaker/fallback) → output guardrails → metering event
  - Local caches invalidated via pub/sub
- **State:** PostgreSQL with RLS; Redis (counters, exact cache, denylist); vector store (per-tenant semantic cache); Key Vault/KMS
- **Telemetry:** events go to Kafka/Event Hubs, then to ClickHouse analytics, encrypted object storage (payloads, WORM audit anchors) and an OTel Collector feeding Grafana/Azure Monitor/Datadog and the SIEM
- **Workers:** discovery, price import, budget resets, backups, SCIM handlers, anomaly and eval jobs

### 12.2 Core entities
- **Identity:** Organization (sso_enforced, verified_domains, residency); IdentityProviderConfig (tenant_id, client_id, cert_ref, role_mappings); User; Identity (provider = password or entra, subject = `tid:oid` or email, password_hash, verified_at); MfaFactor (totp or webauthn)
- **Access:** Project, Team, Membership (principal, scope, role), Role, Permission, PolicyRule (ABAC)
- **Sessions:** Session (hash, device, ip, last_seen, absolute_expiry); RefreshToken (hash, family_id, parent_id, used_at, revoked_at)
- **Machine:** ServiceAccount; ApiKey (hash, prefix, last4, owner, project, scopes, limits, expiry, ip_allow, tags)
- **Catalog:** Provider → Subscription → Account (endpoint, region, secret_ref, health); Model (account, provider_model_id, type, lifecycle, first/last seen); PriceVersion (input, output, cached_read, cache_write, reasoning, hourly, effective dates); Capability
- **Policy:** VirtualModel/RoutePolicy (strategy, targets, weights, conditions, fallback_chain); RateLimitPolicy; Budget (scope, period, amount, action); GuardrailPolicy
- **Records:** RequestLog (trace_id, key, project, model, account, status, latency, ttft, tokens, cost, cache_hit, fallback_reason, verdicts, payload_ref); AuditEvent (seq, prev_hash, hash, actor, action, diff); BackupSnapshot (checksum, encrypted ref); Conversation/Message; McpServer/Tool/ToolPolicy (Phase 3)

---

## 13. Recommendations

1. **Ship no provider traffic before M1–M5 and M11.** Without tenant isolation, RBAC and hashed keys, a gateway is a shared provider key with a nice UI.
2. **For Entra, use app roles plus SCIM rather than group claims plus JIT alone.** This avoids the 200-group overage trap and gives real deprovisioning.[70][14] Revoke everything on `active=false`.
3. **For email/password, default to invitation or approval, mandatory MFA, and a 12–15 character minimum.** A self-registered Gmail user then gets no models until an admin assigns a project.
4. **Make "unpriced = blocked" a policy**, or budgets quietly fail.
5. **Pin the OTel GenAI version** behind an attribute-mapping layer.[57]
6. **Define streaming failure semantics explicitly:** fall back only before the first token, send a terminal error event after it, and cancel on client disconnect.
7. **Prepare EU AI Act deployer evidence now.** Transparency duties already apply, and Annex III duties land on 2 Dec 2027.[71]

## 14. Caveats

- Only batch 1 of the screenshots was described. The listed gaps may be covered by later batches, so reconcile the spec when they arrive.
- Monitoring/Attribution/Admin page contents are proposals, because only menu names were visible.
- A few §10 items rest partly on third-party sources and should be re-verified before a buy-vs-build decision: TrueFoundry pricing and OpenRouter's Business-tier credit fee.
- Some summaries date NIST 800-63B-4 to 26 Aug 2025 rather than 31 Jul 2025, or call the 15-character rule only "recommended". The final, dated 31 July 2025, states in §3.1.1.2 that verifiers "SHALL require passwords used as a single-factor authentication mechanism to be at least 15 characters".
- Effort estimates are indicative and assume managed cloud services.

## Sources

1. [cyberunit](https://cyberunit.com/insights/nist-password-guidelines-2026-update/)
2. [cheatsheetseries.owasp.org](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
3. [hyscaler](https://hyscaler.com/insights/litellm-proxy-tutorial/)
4. [skycloak](https://skycloak.io/blog/oauth-best-practices/)
5. [github](https://github.com/oidc-wp/openid-connect-generic/pull/708)
6. [github](https://github.com/open-webui/open-webui/issues/28711)
7. [docs.azure.cn](https://docs.azure.cn/en-us/entra/identity-platform/access-tokens)
8. [learn.microsoft.com](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens)
9. [andrewconnell](https://www.andrewconnell.com/articles/entra-id-microsoft-365-developers-guide/)
10. [andrewconnell](https://www.andrewconnell.com/articles/entra-id-whats-the-difference-between-single-vs-multi-tenant/)
11. [jwttoolkit](https://jwttoolkit.com/issuers/azure-ad/)
12. [ssojet](https://ssojet.com/blog/entra-multi-tenant-app-registration-admin-consent)
13. [oneuptime](https://oneuptime.com/blog/post/2026-08-10-entra-group-claims-overage/view)
14. [oneuptime](https://oneuptime.com/blog/post/2026-08-10-entra-app-roles-vs-group-claims/view)
15. [learn.microsoft.com](https://learn.microsoft.com/en-us/entra/identity-platform/access-token-claims-reference)
16. [learn.microsoft.com](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference)
17. [kloudvin](https://kloudvin.com/article/entra-id-token-claims-app-roles-on-behalf-of-flow/)
18. [clerk](https://clerk.com/articles/microsoft-entra-id-saml-integration-for-saas-apps-2)
19. [ssojet](https://ssojet.com/white-papers/scim-deprovisioning-signals-latency/)
20. [docs.azure.cn](https://docs.azure.cn/en-us/entra/identity-platform/app-resilience-continuous-access-evaluation)
21. [entraidfieldnotes](https://entraidfieldnotes.com/demystifying-continuous-access-evaluation/)
22. [centraleyes](https://www.centraleyes.com/nist-password-guidelines/)
23. [password](https://password.so/guides/nist-password-guidelines)
24. [practiceyourpolicy](https://practiceyourpolicy.com/rule-changes/nist-800-63b-4/)
25. [smartsuite](https://www.smartsuite.com/frameworks/nist-sp-800-63b-authentication-and-lifecycle-management)
26. [passwordgeneratorlab](https://passwordgeneratorlab.com/guides/nist-password-guidelines/)
27. [tools.jarhalab.com](https://tools.jarhalab.com/guides/how-to-pick-argon2id-parameters)
28. [ustechautomations](https://ustechautomations.com/resources/blog/password-hashing-argon2id-owasp-minimum-settings)
29. [github](https://github.com/OWASP/CheatSheetSeries/blob/master/cheatsheets/Session_Management_Cheat_Sheet.md)
30. [cheatsheetseries.owasp.org](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
31. [mojoauth](https://mojoauth.com/blog/session-fixation-rotation-and-reauthentication)
32. [trustedsec](https://trustedsec.com/blog/appsec-cheat-sheet-session-management)
33. [ietf](https://www.ietf.org/ietf-ftp/rfc/rfc9700.pdf)
34. [apiguide](https://apiguide.dev/specifications/oauth-security-bcp)
35. [rfc-editor](https://www.rfc-editor.org/info/rfc9700/)
36. [scalekit](https://www.scalekit.com/blog/oauth-2-0-best-practices-rfc9700)
37. [aigateway.envoyproxy.io](https://aigateway.envoyproxy.io/release-notes/v1.0/)
38. [portkey](https://portkey.ai/docs/product/ai-gateway/circuit-breaker)
39. [news.sulat.com](https://news.sulat.com/2026/11/21/cloudflare-ai-gateway/)
40. [en.ittrip.xyz](https://en.ittrip.xyz/ai/azure-apim-ai-gateway)
41. [learn.microsoft.com](https://learn.microsoft.com/en-us/azure/api-management/genai-gateway-capabilities)
42. [ai.miraheze.org](https://ai.miraheze.org/wiki/Kong_AI_Gateway)
43. [techjacksolutions](https://techjacksolutions.com/ai-tools/llm-gateways/kong-ai-gateway-security-and-cost-controls/)
44. [tejokumar.medium.com](https://tejokumar.medium.com/build-a-multi-tenant-mcp-gateway-on-kubernetes-with-envoy-ai-gateway-and-istio-9636cbc71211)
45. [truefoundry](https://www.truefoundry.com/guardrail)
46. [truefoundry](https://www.truefoundry.com/docs/ai-gateway/guardrails-configuration)
47. [hivebook](https://hivebook.wiki/wiki/portkey-ai-production-llm-gateway-with-retries-and-guardrails)
48. [aidren](https://aidren.co.uk/learn/owasp-top-10-for-llm-applications.html)
49. [sekrd](https://sekrd.com/blog/owasp-llm-top-10-2025-for-app-builders)
50. [usercentrics](https://usercentrics.com/knowledge-hub/eu-ai-act-high-risk-delay-article-50-transparency-consent/)
51. [williamlaurentavocat](https://williamlaurentavocat.com/en/notes/ai-act-timeline-digital-omnibus/)
52. [technology](https://www.technology.org/2026/10/13/eu-ai-act-deadlines-after-the-digital-omnibus-what-applies-from-december-2026-to-august-2028/)
53. [aibound](https://aibound.com/glossary/owasp-top-10-for-llm-applications)
54. [dev](https://dev.to/azena-ai/opentelemetrys-genai-semantic-conventions-are-not-stable-yet-heres-what-actually-shipped-in-2026-3mke)
55. [hidekazu-konishi](https://hidekazu-konishi.com/entry/opentelemetry_genai_semantic_conventions_guide.html)
56. [sentryml](https://sentryml.com/posts/opentelemetry-genai-semantic-conventions-instrumenting-llm-apps/)
57. [testmuai](https://www.testmuai.com/learning-hub/opentelemetry-llm-metrics-taxonomy/)
58. [docs.litellm.ai](https://docs.litellm.ai/docs/proxy/budgets)
59. [docs.litellm.ai](https://docs.litellm.ai/docs/proxy/budget_fallbacks)
60. [tetrate](https://tetrate.io/blog/envoy-ai-gateway-v1-0-release)
61. [embeddings](https://embeddings.au/ai-gateway/kong/)
62. [computingforgeeks](https://computingforgeeks.com/litellm-proxy-llm-gateway/)
63. [theaiengineering](https://theaiengineering.com/articles/envoy-ai-gateway)
64. [truefoundry](https://www.truefoundry.com/blog/braintrust-alternatives)
65. [truefoundry](https://www.truefoundry.com/pricing)
66. [miamimike](https://miamimike.ai/truefoundry-review/)
67. [truefoundry](https://www.truefoundry.com/docs/ai-gateway/guardrails-best-practices)
68. [continuumcode](https://continuumcode.ai/guides/cloudflare-ai-gateway/)
69. [developers.cloudflare.com](https://developers.cloudflare.com/ai-gateway/changelog/)
70. [github](https://github.com/thresh97/aigw-entra-groups-claim-vs-roles)
71. [lelatent](https://lelatent.com/en/society/eu-ai-act-timeline-after-2026-delay/)
