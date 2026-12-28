# Extended features

These are features 33 to 47 in the feature list. All numeric limits are starting proposals.

## 33. Load balancing (release 1)

Traffic is shared across several accounts or regions of the same provider, so one account reaching its limit does not stop the service.

- **Includes:** weighted sharing, least-busy choice, lowest-delay choice, and automatic removal of unhealthy accounts
- **Limits:** tracks each account's remaining requests and tokens, and moves traffic before the limit is reached
- **Keep related requests together:** a conversation using provider prompt caching stays on one account where possible, because moving it loses the cache saving
- **Rule:** traffic moves only between accounts allowed by the project's region and data rules
- **Depends on:** 6, 7, 10
- **Done when:** one account returning rate-limit errors causes no failed user requests while another has capacity

## 34. Emergency stop (release 1)

An authorized person can block a model, key, user, project or provider at once, during a leak, a cost spike or a bad model release.

- **Includes:** a preview of affected projects, a required reason, an optional end time, and a clear message to callers
- **Requests in progress:** choose to let them finish or cancel them
- **Who can use it:** platform owner, organization admin and security admin; project admins only for their own project
- **Rule:** stopping needs one person, but restarting a security stop needs a second person
- **Depends on:** 4, 5, 11
- **Done when:** every gateway instance blocks new requests within 10 seconds, and the action appears in the audit log

## 35. Access requests (release 1)

Developers ask for a model, key, higher limit or bigger budget inside the product, instead of by email.

- **Includes:** request form, business reason, estimated cost, approval steps, comments, reminders, notifications
- **Automatic approval:** optional for low-cost models inside an existing budget
- **Temporary access:** approvals can expire and are listed in access reviews
- **Rule:** nobody can approve their own request
- **Depends on:** 4, 5, 11, 13
- **Done when:** an approval changes access immediately and records who asked, who approved and why

## 36. Prompt library (release 2)

Teams store prompts centrally, so wording can change without releasing new application code.

- **Includes:** versions, variables, comparison between versions, test cases, comments, approval, rollback
- **Environments:** separate development, test and production versions, called by a fixed name
- **Tracking:** cost, delay and errors for each version
- **Rule:** production versions cannot be edited, only replaced; secrets are rejected on save
- **Depends on:** 4, 9, 16
- **Done when:** a team can return to the previous version in one step without a code release

## 37. Batch jobs and priority queues (release 2)

Large jobs that can wait run separately, so they never slow down live users.

- **Includes:** file upload, progress, pause, cancel, retry of failed rows only, result download
- **Priorities:** live, normal and background, with a maximum waiting time for each
- **Cost:** uses provider batch prices where offered, and shows an estimate before starting
- **Rule:** the estimated cost is reserved from the budget before the job starts
- **Depends on:** 8, 11, 13
- **Done when:** a full background queue causes no measurable delay to live requests

## 38. More AI types (release 2)

The same keys, budgets, tags and logs cover more than text.

- **Order:** speech to text and text to speech, then document reranking, images, and live voice last
- **Prices:** by minute, character, image or search, as well as by token
- **Safety:** file size and type limits, malware scan, and content checks for images
- **Live voice:** needs long-lived two-way connections, so it should be designed and tested separately
- **Depends on:** 8, 9, 20
- **Done when:** each type appears in cost, budget and audit reports exactly like chat

## 39. Safe model changes (release 2)

A new model is proven on real work before everyone is moved to it.

- **Offline test:** run saved test cases against the old and new models
- **Shadow test:** copy a sample of live requests to the new model without showing its answers to users
- **Gradual move:** 5%, 25%, 50%, then 100% of traffic
- **Automatic rollback:** when errors, delay or cost pass a set limit
- **Rule:** shadow tests cost extra and copy data, so they need a budget and the same privacy rules
- **Depends on:** 22, 24; quality is compared by people until 29 is ready
- **Done when:** a poor model is rolled back automatically, with a report showing why

## 40. Settings as code (release 2)

Settings are reviewed, versioned and moved between environments in the same way as software.

- **Includes:** export and import, change preview, approval, rollback, Terraform support, command-line tool
- **Environments:** development, test and production, each with its own secrets
- **Drift check:** warns when someone changes production by hand
- **Rule:** files contain references to secrets, never the secrets themselves
- **Depends on:** 5, 6, 18
- **Done when:** a new environment can be built from files, and every production change has an approver

## 41. Model retirement assistant (release 2)

Projects are warned and moved before a provider withdraws a model.

- **Includes:** retirement dates, affected projects, aliases, prompts and fallback routes, plus usage in the last 30 days
- **Warnings:** 90, 30 and 7 days before the date, or at once for a sudden withdrawal
- **Replacement:** suggests models with matching abilities, then compares cost, speed and test results
- **Rule:** the owner approves the change; only a previously approved fallback is used automatically
- **Depends on:** 7, 8, 39
- **Done when:** no production project is still calling a model on its retirement date

## 42. AI coding tool control (release 3)

Coding assistants use the gateway, so the company can see and limit their cost.

- **Includes:** personal keys, budgets for each developer and team, approved models, usage by tool
- **Compatibility:** works only with tools that allow a custom API address; Claude Code [supports connecting through a gateway](https://code.claude.com/docs/en/llm-gateway)
- **API formats:** the gateway must accept each tool's own request format, not only the OpenAI style
- **Privacy:** source code is sensitive, so prompt logging is off by default
- **Depends on:** 9, 11, 13, 20
- **Done when:** a developer can connect a supported tool with company sign-in and see personal usage

## 43. Privacy-based routing (release 2)

Sensitive requests go only to regions, providers or company-hosted models that are approved for that data.

- **Levels:** public, internal, confidential and restricted
- **How the level is set:** by project first, then raised if personal data or secrets are detected
- **Actions:** allow, hide sensitive values, send to an approved model, or block
- **Rule:** fallback, load balancing, caching and testing follow the same level; if no approved route exists, the request is blocked
- **Depends on:** 20, 22, 26
- **Done when:** tests show restricted data cannot reach an unapproved region by any route, including fallback

## 44. Runaway agent protection (release 2)

An agent that repeats itself or spends too much is stopped before the cost grows.

- **Limits for each run:** model calls, tokens, cost, time and depth of agents calling other agents
- **Loop detection:** nearly identical requests repeated within one run
- **Actions:** warn, slow down, ask a person to continue, or stop
- **Starting point:** set limits for each agent from its normal use
- **Rule:** requests without a run ID use the key's limits instead
- **Depends on:** 12, 13, 23
- **Done when:** a looping test agent stops at its limit, and its owner receives the reason and the call history

## 45. Savings advisor (release 3)

The product finds places where money can be saved without a noticeable loss of quality.

- **Suggestions:** cheaper models, better caching, shorter prompts, batch processing, lower reasoning effort
- **Evidence:** estimated saving, quality comparison, delay and confidence level
- **After a change:** measures the actual saving against the estimate
- **Rule:** never changes a model without the owner's approval
- **Depends on:** 21, 23, 29, 39
- **Done when:** each accepted suggestion shows its real saving after 30 days

## 46. Ask your data (release 3)

People ask questions such as “Why did cost rise yesterday?” and get an answer with its figures.

- **Includes:** short answer, chart, filters used, link to the matching dashboard, saved questions
- **Accuracy:** uses the same calculations as the dashboards, and says when data is missing
- **Rule:** answers use only data the person is allowed to see, and never show prompts or replies
- **Depends on:** 4, 14, 24
- **Done when:** answers match the dashboards on a fixed set of test questions

## 47. Regional deployment (release 1)

Each region runs a complete, separate copy of the product. The UAE is first, followed by the EU, India and the US. See [Regions](architecture/regions.md).

- **Inside each copy:** both services, the admin website, databases, secrets, logs, backups and AI models
- **Shared by all copies:** source code, releases and public price lists, never customer data
- **Customer choice:** an organization belongs to one region, chosen when it is created, and uses that region's web address
- **Model rule:** only models that process requests inside the region can be switched on
- **Rule:** no shared database, no sign-in shared between regions and no fallback to another region
- **Supporting tools:** email, alerts and error tracking must follow the same region rule or carry no customer data
- **Depends on:** 3, 6, 7, 10
- **Done when:** a new region is created from settings alone, and tests show that no request, record or backup leaves it
