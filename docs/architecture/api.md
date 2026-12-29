# API

There are two APIs in each region. Applications call the Gateway API. The admin website calls the Control API.

![Two APIs: one for applications, one for the admin website](../../diagrams/api.svg)

| File | What it is |
| --- | --- |
| [gateway.openapi.yaml](../../api/gateway.openapi.yaml) | The Gateway API: 5 operations and every error code |
| [control.openapi.yaml](../../api/control.openapi.yaml) | The Control API: 210 operations, each with the permission it needs |
| [usage-record.schema.json](../../api/usage-record.schema.json) | The record the Gateway sends to the Worker after each request |

## Main decisions

| Decision | Reason |
| --- | --- |
| One format for every provider, following OpenAI's | Most tools already speak it, so existing apps change only the address and the key. The Gateway translates for Claude, Amazon, Azure and others |
| Support both OpenAI chat formats from the start | The older one is widely used; the newer one is needed for tools together with reasoning |
| Put everything of our own in one `gateway` object | It never collides with a provider's fields |
| Refuse unknown fields | Callers learn about a mistake at once, instead of losing a setting silently |
| Playground calls pass through Control | API keys and tokens never reach the browser |
| Costs are sent as text, for example `"0.0006640000"` | Nothing is lost to rounding |

## Gateway API

Address: `https://api.uae.<domain>/v1`

| Operation | Use |
| --- | --- |
| `POST /chat/completions` | Chat for existing applications |
| `POST /responses` | Chat for new applications, and for tools with reasoning |
| `POST /embeddings` | Turn text into vectors |
| `GET /models` | Models this key may use |
| `GET /models/{name}` | One model and its abilities |

### Example

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://api.uae.example.com/v1",
    api_key="gw_uae_...",
    default_headers={"Gateway-Tags": "platform=legal-portal"},
)

reply = client.responses.create(
    model="chat-default",
    input="Summarise this contract in three lines.",
    extra_body={"gateway": {"tags": {"api_operation": "summarise"}}},
)

print(reply.output_text)
print(reply.gateway["cost"]["total_usd"], reply.gateway["warnings"])
```

### What a request can add

| Setting | Meaning |
| --- | --- |
| `tags` | Platform, module, process, operation, agent and other tags |
| `run_id`, `work_item` | Group the calls of one job or document |
| `fallback` | Models to try next; an empty list switches fallback off |
| `on_mismatch` | Adjust a value that does not fit the model, or reject the request |

Tools that cannot change the request body can send tags in the `Gateway-Tags` header. The person, team and organization always come from the key or a checked token, never from the request text.

### What every reply adds

The request ID, run ID, model used, provider, region, number of attempts, cost and a list of every change the Gateway made.

In a stream, the Responses format carries this in its last event. The older chat format carries it in the last part, only when `include_usage` is on, because simple applications can fail on a part with no text.

### Rules that keep data in the region

- Replies are never saved at the provider. The Gateway always sends `store: false`, because [the Responses format saves replies by default](https://developers.openai.com/api/docs/guides/migrate-to-responses.md).
- Features that need saved replies are refused: `previous_response_id`, `conversation` and `background`.
- Tools that run at the provider are refused in release 1. For example, OpenAI processes Code Interpreter and File Search [only in the US and Europe](https://developers.openai.com/api/docs/guides/data-residency).
- An API key names its region, so a key sent to the wrong region gets a clear error.

### Errors and retries

Every error has a message, a code, the request ID and a clear answer to "should I try again?".

| Situation | Status | Try again? |
| --- | --- | --- |
| The request is wrong | 400, 404, 413, 422 | No |
| The key is wrong | 401 | No |
| The budget is used up | 402 | No |
| Not allowed, or stopped by an administrator | 403 | No |
| The same request is still running | 409 | Yes, after a moment |
| A limit is reached | 429 | Yes, after the time in `Retry-After` |
| The Gateway failed | 500 | Yes |
| The provider failed or was too slow | 502, 503, 504 | No, the Gateway has already retried |

Sending an `Idempotency-Key` makes a repeat safe for one hour: the first reply is returned with no second charge.

## Control API

Address: `https://uae.<domain>/api/v1`

| Group | Operations | What it covers |
| --- | --- | --- |
| Sign-in | 10 | Microsoft or email and password, reset, session renewal |
| First setup | 3 | The first platform owner and emergency account of a new region, from a one-hour link |
| My account | 15 | Profile, devices, second factors, notifications |
| Organization | 24 | Settings, company sign-in, people, roles, invitations |
| Projects | 37 | Projects and the routes they may call, teams, service accounts, access requests and yearly checks |
| Providers and models | 28 | Accounts, secrets, deployments and their ability tests, allowed models, prices, cost calculator |
| Traffic control | 23 | Routes, API keys, limits, budgets, emergency stops |
| Usage and cost | 16 | Dashboards, request search, runs, tags and tag rules, hosting costs, saved prompts |
| Playground | 8 | Conversations with one or two models, and embedding tests |
| Operations | 25 | Health, alert rules with a 30-day preview, settings history, backups and comparisons, audit log, the trial notice |
| Region | 21 | Organizations with their models and totals, emergency accounts, approved locations, public models, abilities, prices and exchange rates; platform owners only |

### Rules

- **Sign-in:** a secure cookie that scripts cannot read. Changes are accepted only from the admin website's own address.
- **Permissions:** each operation needs a named permission, checked on the server. A person sees only their own organizations and projects.
- **Second factor again:** needed before saving secrets, creating keys, changing roles or sign-in, approving prices, restoring settings, adding an emergency account and changing the models an organization may use.
- **Two people:** nobody can approve their own access request, contract price, settings restore or credential restore, or lift their own security stop.
- **Emergency stop:** needs no second factor, because speed matters more. A preview shows who would be affected.
- **Editing at the same time:** if someone else changed the record first, the second change is refused.
- **Secrets:** a provider secret can be saved but never read back. An API key is shown once.
- **Prompts:** one operation reads saved prompts. It needs the Prompt reader role and a reason, and every view is logged.
- **Totals that match:** every dashboard uses the same filters and can be frozen at one moment.

## Test results

All 33 checks passed on December 29, 2026, on PostgreSQL 18.7, using the official OpenAI library for Python, version 3.76.1.

The OpenAI library is used because its format is the common one, not because the models come from OpenAI. Translation for the other providers is tested in [Providers](providers.md).

The checks cover normal replies, streaming, errors, retries and tags, and compare the API files with the database design. The Gateway does not exist yet, so the library was tested against a small stand-in that follows these files.

### Run the tests

The easiest way is the same as in GitHub Actions: `sh infrastructure/ci/design-checks.sh`, after starting a throwaway database with `eval "$(sh infrastructure/ci/start-test-services.sh)"`. It also checks that rebuilding the Control API file changes nothing.

Or by hand. Use a new, empty database, never a real one.

```bash
pip install openai openapi-spec-validator jsonschema pyyaml
createdb gateway_checks
psql -v ON_ERROR_STOP=1 -1 -d gateway_checks -f database/schema.sql
PSQL="psql -d gateway_checks" python3 api/tests/check_api.py
```

After a database change, rebuild the Control API file:

```bash
psql -Atq -d gateway_checks -f api/tools/columns.sql | python3 api/tools/build_control_api.py
```

## Changes after launch

- New fields may be added at any time. Removing or changing one needs a new version, such as `/v2`.
- An old version keeps working for at least 12 months. This is a starting proposal.

## Later releases

| Release | What it adds |
| --- | --- |
| 2 | Claude's own Messages format for callers; speech, reranking and images; batch jobs; prompt library; settings as code; automatic user removal (SCIM) |
| 3 | Agent and MCP gateway; other request formats for coding tools; quality ratings |
