# Decisions

What has been decided, and what is still open. All decisions below are from December 28 and 29, 2026.

## Decided

| Topic | Decision | Details |
| --- | --- | --- |
| Name | LLM Gateway, for now | A final name can come later |
| Goal of the repository | Ready to use: anyone can fork it and run the finished product without outside accounts | [Ready to use](build-order.md#ready-to-use) |
| Providers, web address, email and cloud | Added later as settings, without changing the code | [Ready to use](build-order.md#ready-to-use) |
| License | MIT: anyone may use, change, share and sell it, free of charge | [License](../LICENSE) |
| Regions | A full, separate copy in each region, UAE first | [Regions](architecture/regions.md) |
| Services | Two at launch: Gateway and Control | [Backend architecture](architecture/backend-architecture.md) |
| Languages for code | Python for services, TypeScript for the admin website | [Tech stack](architecture/tech-stack.md) |
| Website components | shadcn/ui | [Tech stack](architecture/tech-stack.md#main-libraries) |
| Website charts | Recharts | [Tech stack](architecture/tech-stack.md#main-libraries) |
| Playground | Compares two models side by side from the first release | [Screens](screens.md#playground) |
| Website style | Quiet and clear, in the direction of Stripe and Vercel | [Screens](screens.md#look) |
| Providers | Many, not only OpenAI, including models we host ourselves | [Providers](architecture/providers.md) |
| Teams | A team has its own budget, limits and reports | [Identity and access](identity-and-access.md#teams) |
| Arabic | English first, with everything needed to add Arabic built in from the start | [Languages](architecture/languages.md) |
| Keeping usage records | 24 months for now | [Database](architecture/database.md) |
| Who creates an organization | Only the platform owner; everyone else joins by invitation or company sign-in | [Identity and access](identity-and-access.md) |
| Cloud for the UAE | Azure | [Regions](architecture/regions.md) |
| Limits and budgets cannot be checked, because the fast store is down | Calls continue for 60 seconds, then are refused | [Gateway inner workings](architecture/gateway-internals.md) |
| A caller sets no output limit | The project's standard limit of 8,000 tokens applies | [Gateway inner workings](architecture/gateway-internals.md) |
| Invitations and password links | Invitations work for 7 days, password links for 30 minutes | [Screens](screens.md) |
| Email confirmation and sessions | A confirmation link works for 24 hours. Access lasts 10 minutes before it is renewed. A session ends after 12 hours without use, and after 30 days in any case | [Identity and access](identity-and-access.md#sessions-and-refresh-tokens) |
| Ending a session | Refused at once: every signed-in request checks that its session is still open | [Identity and access](identity-and-access.md#sessions-and-refresh-tokens) |
| Renewals in the audit log | Every renewal leaves an audit entry, like every other change | [Identity and access](identity-and-access.md#sessions-and-refresh-tokens) |
| Where the audit fingerprints are copied | Every hour, the Worker copies the newest fingerprint of each log to a folder on its own volume, apart from the database. The Worker writes it and Control only reads it. A check compares every copy with the log, so an end that was cut off is found | [Security plan](security-plan.md) |
| Refused tries in the audit log | A member's refused try goes into their organization's log. Someone outside the organization leaves nothing there, so nobody can fill another customer's log | [Identity and access](identity-and-access.md) |
| "Sign out all devices" | Signs out this device too. A password change keeps this device signed in | [Identity and access](identity-and-access.md#sessions-and-refresh-tokens) |
| Changes from another website | Every change must send the website's own address as its Origin. A change without one is refused too | [Identity and access](identity-and-access.md#sessions-and-refresh-tokens) |
| Someone who must have a second step but has none | Can only add it, see their profile and devices, and sign out | [Identity and access](identity-and-access.md#the-second-step) |
| The second emergency account | Setup finishes with one. The settings page warns until there are two | [Identity and access](identity-and-access.md#the-very-first-administrator) |
| Removing the last second step | Refused while the password is shorter than 15 characters: choose a longer one first | [Identity and access](identity-and-access.md#the-second-step) |
| Microsoft's sign-in address | Microsoft has one worldwide address and none inside a region. The UAE may call `login.microsoftonline.com`, for sign-in only, through the region file's `sign_in_hosts`. Other regions list nothing until the owner approves it there | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| Microsoft and the second step | Microsoft's own second step counts when its token says one was used (`amr` contains `mfa`). Otherwise someone with an app here enters a code, and an administrator without one must add an app | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| Roles from Microsoft | At every sign-in, roles from role links follow the person's Entra app roles: added and removed. Roles given in this product are marked apart and never removed this way | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| The stand-in for Microsoft | Lives in the tests only, so nothing fake can sign anyone in on a real server | [Contributing](../CONTRIBUTING.md#microsoft-company-sign-in) |
| Checking Microsoft's tokens | joserfc, from the Authlib project. Authlib's own token module is marked for removal and points to it, and the code exchange is one plain request with httpx | [Tech stack](architecture/tech-stack.md) |
| Microsoft-only email domains | Count only once proved with a DNS record. Platform owners keep their password, so a region can always be reached | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| Approving a Microsoft tenant | By signing in from it: the tenant ID comes only from Microsoft's checked token, never typed in, so no organization can claim another company's tenant | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| Who owns a domain | Several organizations may add a domain; only one can prove it. The first to prove it keeps it, and the others' unproved claims are removed, with an entry in their own audit log | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| One permission check | Every operation of an organization or of the region takes its permission from the API file (`x-permission`, `x-second-factor`). A route without the check, or outside the API file, stops Control from starting | [Identity and access](identity-and-access.md#what-each-role-may-do) |
| Giving roles | Nobody gives a role with more rights than their own, by role or by invitation. So only a platform owner gives Finance admin, which may change prices | [Identity and access](identity-and-access.md#what-each-role-may-do) |
| Giving the Prompt reader role | The one exception: an organization admin gives it to someone else, never to themselves, with a reason and an end date at most 30 days ahead. Never by invitation | [Identity and access](identity-and-access.md#what-each-role-may-do) |
| Microsoft accounts and invitations | An invitation counts for a Microsoft account only when the inviting organization approved its tenant and proved the domain of the invited address. Then it is accepted also at the first Microsoft sign-in | [Identity and access](identity-and-access.md#microsoft-company-sign-in) |
| Token issuers of workload identities | Each region file has a list `token_issuer_hosts`, empty at the start. A workload identity can name only an issuer on that list, and step 1.18 checks it again before fetching the issuer's keys | [Identity and access](identity-and-access.md#applications-calling-the-api) |
| A project's owner | The owner is the person to contact and gets no role from it. Project admin is given apart, like every other role | [Identity and access](identity-and-access.md#what-each-role-may-do) |
| The audience of a workload's token | Always the organization's own, `<PUBLIC_URL>/organizations/<organization_id>`. A token for one organization never works for another, and nobody can claim or detect another organization's workload | [Identity and access](identity-and-access.md#applications-calling-the-api) |
| Lists | 50 rows on a page, at most 200 | [API](architecture/api.md) |
| Second step | Needed from everyone in a new organization; administrators always need it | [Database](architecture/database.md) |
| Models of an organization | The platform owner chooses which models each organization may use. Its own models, projects and keys stay inside that list | [Database](architecture/database.md) |
| Saving prompts | A project can save nothing, only failed requests, a sample, cleaned requests or all requests. Nothing is saved at the start | [Screens](screens.md#project-settings) |
| Sending changes to GitHub | Claude Code makes a branch and a pull request for each step. The project owner merges it | [Build plan](build-plan/README.md) |
| First cloud secret store | Azure Key Vault | [Regions](architecture/regions.md) |
| Made-up example data | Only when asked, with one extra command. A new copy starts empty | [Build order](build-order.md#ready-to-use) |
| Website server | The official nginx image, run as its own unprivileged user. It also passes `/api` to Control | [Tech stack](architecture/tech-stack.md) |
| Website format and lint | Biome | [Tech stack](architecture/tech-stack.md#main-libraries) |
| Scans in GitHub Actions | gitleaks for secrets, run from its checked release; OSV-Scanner for libraries; Trivy for images. Every action is pinned to an exact commit | [Security](../SECURITY.md) |
| Private reports of weaknesses | Switched on in GitHub | [Security](../SECURITY.md) |
| Local mailbox | Mailpit, in Compose. All mail goes through one SMTP interface | [Contributing](../CONTRIBUTING.md#trying-it-without-any-account) |
| Local secret store | An encrypted file (AES-256-GCM, with the `cryptography` library). Control writes it, the Gateway only reads it | [Tech stack](architecture/tech-stack.md) |
| Test model | Its own small service, reached only through the Gateway, with a key, since step 1.19 | [Contributing](../CONTRIBUTING.md#trying-it-without-any-account) |
| Trial notice | Only for administrators: platform owners and people who manage an organization. It shows only the names of the stand-ins, on every page of the frame | [Build plan](build-plan/release-1.md#112-website-foundation-sign-in-and-own-account) |
| Right-to-left test language | `ar-XB`, made from English when the page loads, with every text wrapped in right-to-left marks. Open any page with `?lang=ar-XB` | [Languages](architecture/languages.md) |
| What a project admin sees of the organization's people | Names and email addresses of active people, to choose team members. No roles, projects or activity: those stay on the People page, for roles over the whole organization | [Build plan](build-plan/release-1.md#113-pages-for-people-projects-and-settings) |
| Bringing back a suspended organization | A platform owner can, with a reason for the audit log and a fresh code. Its people get back the access they had | [Build plan](build-plan/release-1.md#113-pages-for-people-projects-and-settings) |
| Emergency accounts on the settings page | Shown to platform owners only, with the warning until there are two: they belong to the whole region, not to one customer | [Identity and access](identity-and-access.md#the-very-first-administrator) |
| Yearly access check | People nobody has confirmed by the end date are suspended | [Screens](screens.md#yearly-access-check) |
| New models | Start as a preview for chosen projects | [Screens](screens.md#add-a-model) |
| Details of the admin website, such as fonts and colors | As drawn | [Screens](screens.md#look) |
| Early test scripts | Stay in the repository, because they check the database and API designs | [Test plan](test-plan.md) |
| Deployment | Planned separately by the project owner | |
| Building | The project owner builds with Claude Code, one step at a time | [Build plan](build-plan/README.md) |
| First cloud secret store | Azure Key Vault, through Microsoft's own libraries. Only the machine's managed identity signs in, so no vault password exists and no sign-in call leaves the region | [Contributing](../CONTRIBUTING.md#keeping-secrets-in-azure-key-vault) |
| A provider account at an address the region does not list | Saved, but switched off, and it cannot be switched on while the address is not listed. An address inside a private network is refused, unless the account is marked as a server of our own and the region file names that server in `own_server_hosts`; the cloud machine's own key service is always refused | [Build plan](build-plan/release-1.md#114-provider-accounts-and-secrets) |
| Changing a provider secret | The new one is tested first, then used. The old one stays readable for 10 minutes for calls already running, then Control switches it off in the vault, because only Control may write there | [Build plan](build-plan/release-1.md#114-provider-accounts-and-secrets) |
| Providers that connect in release 1.14 | The test model, OpenAI and servers of our own that speak OpenAI's format. From part 1 of step 1.21 also Anthropic and Microsoft Foundry, with a key. Amazon Bedrock and SageMaker are shown, but refused until part 2 | [Build plan](build-plan/release-1.md#121-the-other-providers) |
| A model the catalog does not know | A company administrator sees it marked New, but cannot add it. The platform owner adds it to the region's catalog on the Models and prices page and chooses which companies may use it; then the company's administrator connects it. The catalog of each release is loaded at start, and only what is missing is added, so the platform owner's changes stay | [Build plan](build-plan/release-1.md#115-model-catalog-abilities-and-retirement) |
| Who sets a price, from step 1.15 | Someone who may set prices proposes it, and a second person who may set prices approves it. Until then the model cannot be used. A price starts when it is approved at the earliest, never in the past. The Prices page, the history, import and the calculator come in step 1.16 | [Build plan](build-plan/release-1.md#116-prices-exchange-rates-and-calculator) |
| Giving the Finance admin role in the website | On the region's Organizations page, because only a platform owner may give it and a platform owner belongs to no company. A price needs two people who may set prices, so a company needs two finance admins before its first model can be used | [Identity and access](identity-and-access.md#what-each-role-may-do) |
| A price for long requests | As the providers charge it: the input of one request, cached input included, chooses the step, and that step's price then applies to every unit of the request, its output too. A step "over 200,000 tokens" is entered from 200,001 | [Dashboard formulas](dashboard-formulas.md#tokens-and-cost) |
| A contract price and a public price at the same time | The company's own contract price is used, and the public price only when it has none | [Dashboard formulas](dashboard-formulas.md#tokens-and-cost) |
| Signing published settings | Ed25519. Control's key is made at the first start and only Control gets it. Each Gateway copy gets the public half, so a copy cannot sign a version of its own. The key is not in the provider-secret store, because the Gateway can read that store | [Gateway internals](architecture/gateway-internals.md#settings-from-control-to-the-gateway) |
| When settings are published | After every saved change, and every 30 seconds for all organizations. Nothing new is made when nothing the Gateway uses changed. A company that is not active gets a version with only its status | [Gateway internals](architecture/gateway-internals.md#settings-from-control-to-the-gateway) |
| Which version each Gateway copy uses | Each copy reports it in Valkey. The Worker writes a change of version into the database and raises one alert for each refused version | [Gateway internals](architecture/gateway-internals.md#settings-from-control-to-the-gateway) |
| Traces | OpenTelemetry, sent over its web format to `TRACES_URL`, and off when that is empty. The address must be inside the region, like every other. Spans hold names, numbers and error codes only, never a prompt, an answer or an exception's words. Only `TRACES_URL` decides where traces go; `OTEL_` variables can change only how they are sampled and sent | [Gateway internals](architecture/gateway-internals.md#the-life-of-one-call) |
| Valkey users | One user for each part, with only the keys and commands it needs, and one for the health check that may only ask whether Valkey answers. The built-in user is switched off. `valkey.conf` is written again at every start and holds only fingerprints of the passwords. A copy made before gets new passwords for Control and the Worker, as they shared the Gateway's | [Gateway internals](architecture/gateway-internals.md#the-life-of-one-call) |
| API keys | `gw_<region>_` and 43 random letters (32 random bytes). Shown once; Control keeps only its SHA-256 fingerprint, the start and the last four letters. A key works for at most a year, and a replaced key goes on working for 1 to 168 hours. A key of a suspended person, a stopped service account or an archived project leaves the published settings, so it stops within seconds | [Gateway internals](architecture/gateway-internals.md#who-is-calling) |
| The team of a key | Someone who manages only their own keys, such as a developer, may name only a team they are in, because the key's usage counts for that team. Someone who manages all keys of a project may name any active team of it. Leaving a team does not change keys made before; later, admins get a list of such keys. Decided by the owner on 2027-01-02 | [Build plan](build-plan/release-1.md#118-api-keys-and-tokens) |
| Tokens of workload identities | RS256 or ES256, with an end (`exp`) at most 24 hours after the token was made, and a minute of leeway for clocks. The issuer must be on the region's `token_issuer_hosts`, and its keys must be too. They are fetched at most once an hour, or when a token names a key not yet known, and never more than once a minute, also when the issuer does not answer; calls that come meanwhile wait for the one question. An answer must come whole within 5 seconds and be at most 1 MB. A service account belongs to no team: a token may name an active team of its project with `Gateway-Team` | [Gateway internals](architecture/gateway-internals.md#who-is-calling) |
| The caller's address in the Gateway | The address the connection comes from. The `X-Real-IP` header of a proxy counts only when `TRUST_PROXY` is on, as in Control. It is off in the copy started with one command, because nothing stands in front of the Gateway there | [Gateway internals](architecture/gateway-internals.md#who-is-calling) |
| The first answer, chat | From step 1.19: `POST /v1/chat/completions` in OpenAI's format. `model` names a model; route names such as `chat-default` come with routes in step 1.24. One connected model is chosen: usable, of an active account, taking this format, at a place the region approves | [Gateway inner workings](architecture/gateway-internals.md#the-first-answer) |
| Fitting a request to a model | Each project chooses to adjust or refuse, and a caller may choose for one call. An output limit above the model's is reduced; without one, the project's standard limit is used. A reasoning level is lowered to the nearest one the model has, or removed, never raised. Tools and images a model cannot take are always refused, as removing them would change the meaning. Every change is a warning | [Gateway inner workings](architecture/gateway-internals.md#the-first-answer) |
| The input that is too long | Refused in the Gateway only when clearly too long: about 4 bytes for each token, a low estimate. The provider decides the rest, as no counting library is added | [Gateway inner workings](architecture/gateway-internals.md#the-first-answer) |
| The largest body of a call | 20 MB at the start, set with `MAX_BODY_BYTES`, at most 100 MB. Read only up to the limit, and refused once the caller is known | [Gateway inner workings](architecture/gateway-internals.md#the-first-answer) |
| A provider's refusal | Becomes one of our error codes. The provider's own words are never passed on or logged, as they can repeat the prompt | [Gateway inner workings](architecture/gateway-internals.md#the-first-answer) |
| Exact money and rounding | Costs are worked out with 80 digits. Each line is kept with ten decimals, rounded half to even, as `usage.cost_lines` keeps them, and the total is the sum of the lines. An amount in another currency is only for showing, with two decimals | [Dashboard formulas](dashboard-formulas.md#tokens-and-cost) |
| Automatic price updates | Not yet: fetching prices from providers' pages would be a new outside service, which needs the owner's approval. A price file can be imported instead, and it only proposes prices | [Build plan](build-plan/release-1.md#116-prices-exchange-rates-and-calculator) |
| Taking back a proposal | The person who proposed a price may take it back, and anyone who may set prices may decline it with a reason. Nobody approves their own | [Build plan](build-plan/release-1.md#116-prices-exchange-rates-and-calculator) |
| The name of a connected model at its provider | Exactly the name of the model in the catalog, so a call never reaches a model that was not allowed or priced. This also holds for Microsoft Foundry, whose deployment names are chosen freely: a deployment keeps the model's own name, which is what Foundry suggests | [Build plan](build-plan/release-1.md#121-the-other-providers) |
| A model whose ability to stream is not known | Marked as not able to stream, the safe start value: a request for a streamed answer is then refused with a clear error, instead of a stream that may break halfway. The ability test finds it out, and the providers of step 1.21 say it for their own models. A page for writing abilities down by hand waits until the page for model settings | [Build plan](build-plan/release-1.md#115-model-catalog-abilities-and-retirement) |
| Claude from Anthropic | In the US copy only. Anthropic has one address for the world, so the US file lists `api.anthropic.com` with the place "anthropic-us", and every call asks Anthropic to process in the US (`inference_geo`). The EU, India and UAE copies do not list it. Chosen by the owner on January 2, 2027 | [Anthropic](providers/anthropic.md) |
| Microsoft Foundry addresses | Exact addresses only. Azure names each resource freely, so no region file lists a pattern for Foundry; whoever runs a copy adds each resource's address after checking where it runs. Chosen by the owner on January 2, 2027 | [Microsoft Foundry](providers/microsoft-foundry.md) |
| The version of Anthropic's API | `2026-10-21`, the newest, at Anthropic and on Foundry. It refuses `temperature` and `top_p` on every model, so these, `seed` and the penalties are removed with a warning, or refused when the project does not allow changes. Several answers, token probabilities and JSON without a schema are always refused | [Anthropic](providers/anthropic.md#what-changes-and-what-is-refused) |
| Answers of Claude that cannot be used as they are | A schema that was not kept, a paused turn and a finish reason not known yet are the provider's error, never a finished answer | [Anthropic](providers/anthropic.md#finish-reasons-and-errors) |
| Testing the abilities of a model in Anthropic's format | Waits for part 2 of step 1.21, together with Amazon's format, because Control must then translate as the Gateway does. Until then such a test is refused with `not_ready_yet`, and the abilities come from the catalog | [Build plan](build-plan/release-1.md#121-the-other-providers) |
| What everyone who is signed in may read | The region's catalog of models, because it holds no customer data | [API](../api/control.openapi.yaml) |
| The place "this computer" | Approved only in a copy for trying the product, which adds it at its first start. It lets the test model be used, and never exists in a real copy | [Regions](architecture/regions.md) |
| Ideas for later | 14 ideas recorded, none approved yet | [Feature enhancements](feature-enhancements.md) |

## Still open

None of this is needed to build the product or to try it. It matters to whoever runs a copy for real users.

| Topic | Needed before |
| --- | --- |
| Provider accounts, such as Azure or OpenAI | Real models can answer |
| Written confirmation of which Azure models run inside the UAE | An Azure model is used for UAE data |
| Web address | Company sign-in and emails can work outside a test computer |
| Who sends our emails, from inside the region | The first real users sign up |
| How long to keep the audit log | The end of the first year of use |
| Legal check for each region | The first real customer data |

## Design documents

All planned design documents are written, and the pages of the first release are drawn, see [Screens](screens.md). Pages of later releases are drawn when the first release is in use.
