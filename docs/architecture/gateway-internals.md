# Gateway inner workings

How the Gateway decides, reserves, calls and records. All numbers are starting proposals and can be changed in settings.

## The life of one call

1. Read the key or token, and find the organization, project, team and person.
2. Check the request against the model's limits, and add missing tags.
3. Choose the possible models from the route, leaving out any that are not allowed, not healthy or not in the region.
4. Work out the highest possible cost.
5. In one step in the fast store: check emergency stops, then limits, then budgets, and reserve the cost.
6. Call the model. Retry or fall back if needed.
7. Send the reply, part by part when streaming.
8. Replace the reserved cost with the real cost.
9. Put one usage record on the queue.

Step 5 happens in a single visit to the fast store. Either everything is reserved or nothing is, so two calls arriving together can never both take the last of a budget.

How it is built, from step 1.17:

- **One module for each step,** in `services/gateway/src/llm_gateway/call/`. The frame in `frame.py` runs them in order. Later steps fill them in. Step 1 finds the caller from step 1.18 on, see [Who is calling](#who-is-calling).
- **After a failure:** a reserved cost is still given back or corrected (step 8), and a call of a known caller is still recorded (step 9), with its error, also when the caller went away. Not saved: a caller who was never identified, and a repeated call with the same idempotency key.
- **Errors:** all 22 codes of `api/gateway.openapi.yaml`, in the one shape OpenAI libraries read, with `x-should-retry` and, where the caller should wait, `Retry-After`. A test compares them with the API file. A crash answers with `gateway_error` and the plain message. The log keeps its type and where it happened, but not its words. An address or method the Gateway does not have answers in the same shape.
- **Traces:** OpenTelemetry, sent to `TRACES_URL` in OpenTelemetry's web format, and off when it is empty. One span for the call, one for each step, and one child span for each attempt at a model. Spans hold names, numbers and error codes only: no prompt, no answer, and not the words of an exception. Only `TRACES_URL` decides where traces go; OpenTelemetry's own `OTEL_` variables can change how spans are sampled and sent, but not where.
- **No database:** a test stops the build if Gateway code, or the shared code it uses, imports a database library, and checks that a started Gateway has loaded none.
- **Valkey users:** each part has its own user with only what it needs. The Gateway may read the published settings and write its own report, and nothing else. The Worker may read the reports. Control may do its own work but not run Valkey itself. Valkey keeps only fingerprints of the passwords, and no one gets in without a user name.

## Who is calling

Step 1 of a call, from step 1.18, in `call/identify.py` and `tokens.py`:

- **A key** starts with `gw_<region>_`. A key of another region is told so (`wrong_region`) without being looked up. Otherwise its SHA-256 fingerprint is looked up in the published settings. The Gateway never sees a stored key, and Control never keeps one. An unknown key, or one past its end, is `invalid_key`.
- **What leaves a key out of the settings:** revoking it, the end of its overlap after it was replaced, suspending its owner, stopping its service account, removing its team, archiving its project, or suspending the organization. The next version, a few seconds later, no longer has it, so the next call fails.
- **Allowed addresses:** a key may be limited to addresses or ranges. A call from elsewhere is refused after the caller is known (`address_not_allowed`), so it is recorded.
- **A token** is anything else. Its issuer, subject and audience must match a workload identity of an active service account. The audience is always its organization's own address, so a token never works for another organization. The issuer and the address of its keys must both be on the region's `token_issuer_hosts`. Only what the signature proves is believed.
- **Project and team:** a key names its own project and team, and the `Gateway-Project` and `Gateway-Team` headers change nothing. A token gets the project of its service account. `Gateway-Project` may only repeat that project, and `Gateway-Team` may name an active team of it.
- **`GET /v1/models`** lists what the caller may use: models of the project (and, for a key limited to some, only those), not retired, served here by a connected model, and of the kinds this API answers. `GET /v1/models/{name}` shows one, or answers `model_not_found`. Neither is a call to a model, so neither leaves a usage record.
- Nothing of a key or a token is logged, traced or put in an error.

## The first answer

From step 1.19, `POST /v1/chat/completions` answers, in OpenAI's format, normally or streamed (`stream: true`).

- **Step 2, check:** the body must be JSON within the size limit (`MAX_BODY_BYTES`, 20 MB at the start), in the format of the API file. A field that is not listed is refused with `unsupported_field`, a wrong value with `invalid_request`, both naming the field. `store: true` and tools that run at the provider are refused.
- **The body:** read only in step 2, after the caller is known, and only up to the limit. NaN, Infinity, numbers too large to hold, a broken character and very deep nesting are refused as not valid JSON, and a value of the wrong kind is refused, as the API file says: `"0.5"` is not a number. A run ID, in the `Gateway-Run-Id` header or in the body, has at most 200 letters; an empty one counts as none, and one is made.
- **The model:** by its name, chosen as the list of models chooses it: two providers may have a model of the same name, so it is one the project and the key may use and that is served here. A name that exists for this organization but is not allowed is `model_not_allowed`; all retired, `model_retired`. A model of another organization is not found, as if it did not exist.
- **Fitting the request:** the project, or the caller for one call with `gateway.on_mismatch`, chooses to adjust or refuse:

  | What | Adjust | Refuse |
  | --- | --- | --- |
  | Output limit above the model's, under either of its names | Reduced to the model's | `model_mismatch` |
  | No output limit | The project's standard limit, at most the model's | The same |
  | A reasoning level the model lacks | Lowered to the nearest it has, or removed if it has none; never raised | `model_mismatch` |
  | Tools or images the model cannot take | `model_mismatch` | `model_mismatch` |
  | A stream from a model that cannot stream | `model_mismatch` | `model_mismatch` |
  | An input clearly longer than the model takes: its text in UTF-8, about 4 bytes a token, without pictures, sound or files | `context_too_long` | `context_too_long` |

  Every change comes back as a warning. `metadata` and `user` are never sent on, which is a warning too.
- **Step 3, route:** one connected model of the model: enabled or preview, of an active account with an adapter, at a place the region approves. One that takes the caller's format comes first; a chat request can otherwise go to one that takes the other chat format, translated (see below). Routes with steps and sharing come in step 1.24.
- **Step 6, attempt:** the adapter of the account's connection type translates the request; `store: false` is always sent, and nothing of ours (`gateway`, `metadata`, `user`). The call goes only where `llm_shared.provider_route` allows, the same rules as Control's. An account's key is read from the secret store and sent only over https. A provider's answer is read up to 20 MB.
- **A provider's refusal** becomes one of our errors, without its words: 429 is `provider_busy` with its wait, 404 `model_retired`, 400, 413 and 422 `invalid_request`, 408 and 504 `timeout`, and the rest `provider_error`. Retries and fallback come in step 1.24.
- **An answer that cannot be read** is `provider_error`, which a library does not try again, as the provider may already have charged: one of another shape, token counts that are not whole numbers or do not add up, no token counts at all (so no exact cost), or values that cannot be sent on as JSON. The reply's `usage` is the counts that were priced, never the provider's own object. A finish reason is passed on as the provider gave it, as the format is the same.
- **Step 7, reply:** the answer, named by the model asked for, with the `gateway` part and the `Gateway-Model` header. The cost is worked out with the one formula in `llm_shared.cost`, at the price in force: the company's contract price, or else the public one, for the connected model's service tier. When a unit has no price, the total is `null` and `is_complete` false: never $0.

- **A stream** is passed on part by part, as it comes, named by the model asked for. The provider is always asked for its token counts (`include_usage`), so the cost is exact. The choices that end in a part wait for those counts, each in its part, while the other choices go on at once, so every choice keeps its order. The last part before `[DONE]` then carries the `gateway` part: the usage part when the caller asked for it with `stream_options.include_usage`, otherwise the last part with a finish reason. Callers who never ask for usage therefore never get a part without choices.
- **Time limits:** a normal answer, or the first part of a stream, must come within 60 seconds; after that, a stream may fall silent for at most 30 seconds; and the whole request ends at 120 seconds, looking up the provider's address included, and also for a caller who keeps the connection open but stops reading: the model call ends at the limit, and the connection 5 seconds later. The web server then logs `ASGI callable returned without completing response`: expected for such a caller, and without content. Before anything was sent, a limit passed is `timeout` (504). Once a stream has started, a limit passed, a part that cannot be read, a provider's error in the stream, a stream cut off without `[DONE]`, or one without token counts ends it with one error part in the standard shape, and no `[DONE]`: the OpenAI libraries raise it as an error, with its code. The model is never switched after the first part.
- **A caller who leaves:** once the body is read, the Gateway watches the connection. If the caller leaves before the whole reply arrived, normal or streamed, the call is stopped, once, which closes the connection to the provider and so stops the model; the close is protected, so nothing can leave it half done. Steps 8 and 9 still run, always to their end: a leave cannot interrupt them. When a stream ends before the provider's counts, what was used is counted from the text passed on, at about 4 bytes a token, and the cost is then marked as not complete.
- **The steps as a task:** each call's steps run as a task of their own, so a stream goes on after its answer started and steps 8 and 9 run after its last part. When the Gateway stops, it waits up to 10 seconds for such calls.

## The Responses format and embeddings

From step 1.20, `POST /v1/responses` and `POST /v1/embeddings` answer too, through the same nine steps, time limits and checks of the body.

- **Responses:** fitted to the model by the same rules as chat (the table above), read where this format keeps them: the text in `input` and `instructions`, the output limit in `max_output_tokens`, the reasoning level in `reasoning.effort`, pictures as `input_image`. `store: true`, `previous_response_id`, `conversation` and `background` are refused with `unsupported_field`, because each needs the provider to keep data; so are tools that run at the provider. A stream passes each `response.*` event on as it comes, named by the model asked for; the last, `response.completed` or `response.incomplete`, carries the counts that were priced and the `gateway` part. A stream that goes wrong ends with one `error` event that also holds the standard `error` object, so the OpenAI libraries raise it with its code; `response.failed` and the provider's own error event become `provider_error`, without its words.
- **Embeddings:** one text or up to 2,048, or token lists, each within the model's length. A fallback named in the request must be a model of the same vector space, because mixed vectors damage a search index; otherwise `model_mismatch`. The answer must hold one vector for each text, in order, or it is `provider_error`. The cost is for the input tokens.
- **Translation:** when no connected model takes the caller's chat format but one takes the other, the request is translated, following OpenAI's own guide to the two formats, and so are the answer and every part of a stream, back into the caller's format. The token counts are the provider's, so the cost is the same either way. A field the other format cannot say is refused with `model_mismatch`, naming it: for the Responses format, `n` above 1, `stop`, `seed`, the penalties, `logprobs`, and sound; for chat, `include`, reasoning items, files at an address, and other tool choices. A part that only shapes the form of the reply, such as `reasoning.summary`, is left out with a `value_removed` warning, and every translated call gets the `format_converted` warning, naming both formats.
- **Other providers' formats (step 1.21):** each connection type lists, for each of our formats, the adapters that can serve it (`adapters/registry.py`), and the first whose provider format the connected model takes is used. Claude speaks Anthropic's Messages format, so a chat request to it is translated there and back, and a Responses request goes through the chat format first; `format_converted` names our format and Anthropic's. What Anthropic cannot say the same way is removed with a warning or refused, as the project chooses, in step 3, before anything is sent. Each format sends its own headers, and the key goes where that format reads it, so Claude and GPT on one Microsoft Foundry resource use the same key in different headers. A streamed Anthropic answer ends with its `message_stop` event, as it has no `[DONE]`.
- **The check of the API file** (`api/tests/check_api.py`) asks a real Gateway too, when `GATEWAY_URL` and `GATEWAY_KEY` are set: the same official library and the same questions of all five operations. A Gateway test runs it that way, in front of the built-in test model.

## Settings: from Control to the Gateway

| Step | What happens |
| --- | --- |
| 1 | An administrator saves a change in Control |
| 2 | Control checks all settings together and refuses broken ones |
| 3 | Control publishes a new numbered version for that organization, with a signature |
| 4 | Each Gateway copy is told at once, and also looks for itself every 5 seconds |
| 5 | The Gateway checks the signature, then switches to the whole new version at once |
| 6 | It saves a copy on its own disk and reports which version it uses |

- **Bad version:** the Gateway keeps the old one and raises an alert.
- **Control is down:** calls continue with the last version.
- **Gateway restarts while the fast store is down:** it starts from the copy on its disk.
- **What a version holds:** keys as fingerprints, projects, teams, routes, models, prices, limits, budgets and tag rules. Provider secrets are never included, only their address in the vault.
- **Provider secrets:** read from the vault when needed and kept in memory for at most 5 minutes.

How it is built, from step 1.17:

- **When:** after every saved change of an organization. If nothing the Gateway uses changed, no new version is made. Every 30 seconds Control also goes through all organizations, so a change that could not be sent at once follows soon.
- **The signature:** Ed25519. The key is made at the first start, and only Control gets it. Each Gateway copy gets the public half, so a stolen copy cannot make a version of its own. A copy can trust more than one public key while a key is being changed.
- **What is signed:** the organization, the version number and the settings. So no version can be sent to another organization or under another number. An older version never replaces a newer one.
- **A company that is not active:** its version holds only its status, so its calls stop.
- **In Valkey:** each organization's newest version, a list of the newest version numbers, and a channel that tells the copies. Each copy reports every few seconds which version it uses and which it refused.
- **Which copy uses which:** the Gateway has no database login, so the Worker writes each change of version into `ops.gateway_instances`, with an audit entry, and raises one alert for each refused version.
- **On one computer:** two Gateway copies run, each with its own folder for the copy on disk.

## Budgets

### Which budgets apply

A call is checked against every budget it falls under: key, person, team, project and organization. The first one that is full stops it. A budget set to "alert only" never stops a call.

### Reserving the cost

- **Highest possible cost** = input tokens plus 10% for counting differences, plus the output limit, at the prices of the most expensive model the route may use.
- **Output limit:** the caller's own, or the project's standard limit of 8,000 tokens if the caller sets none. The caller sees this as a warning.
- **Check:** money spent, plus money reserved, plus this call must not pass the budget.
- **Afterwards:** the reservation is given back and the real cost is added.

Example: a team has $5.00 and has spent $4.60. One call is running with $0.30 reserved. A new call that could cost $0.15 is refused, because $4.60 + $0.30 + $0.15 is more than $5.00. If the running call ends at $0.10, the total is $4.70 and the new call fits.

### When something goes wrong

| Case | What happens |
| --- | --- |
| A Gateway copy dies during a call | The reservation is given back once the longest allowed call time has passed |
| The usage record arrives later | The real cost is still added |
| The same record arrives twice | It is counted once |
| The fast store loses its data | Totals are rebuilt from the saved requests |
| Real cost is higher than reserved | The real cost is counted, and the difference is reported so the estimate can be improved |

### Near and at the limit

- Alerts at 50%, 80% and 100%, each sent once per period.
- **Block:** new calls get a clear "budget reached" error. Running calls may finish.
- **Cheaper route:** from 80%, calls move to the cheaper route. At 100% they are blocked. Each budget can set its own percentage; 80 is the start value.
- A budget period follows the time zone of the budget, so a month starts at midnight in Dubai for a Dubai budget.

## Limits

| Limit | How it is counted |
| --- | --- |
| Requests per minute | Over the last 60 seconds, not the clock minute, so nobody gets double at the change of a minute |
| Tokens per minute | Reserved like money, then corrected to the real number |
| Calls at the same time | A place is freed when the call ends, or after the longest allowed call time |

A refused caller is told how long to wait.

## Choosing a model

A route has steps. Models in the same step share the traffic. The next step is the fallback.

1. Refuse the call if the project may not call this route. Then remove models that the project may not use, that cannot do what was asked, that are stopped, or whose account is paused.
2. Share the rest by weight, by fewest running calls or by shortest delay, as set for the route.
3. Keep one conversation on one account where possible, so the provider's own cache keeps saving money.
4. Move traffic away from an account before it reaches the provider's limit.

If nothing is left in any step, the caller gets a clear error naming the reason.

## Retries and fallback

| Provider's answer | What the Gateway does |
| --- | --- |
| Too many requests (429) | Try another account; if there is none, wait as told and retry |
| Server error or timeout | Retry after about 0.5 seconds, then 1 second, then fall back |
| Bad request (400) | Return the error, no retry |
| Sign-in refused (401, 403) | Pause the account, alert its owner, fall back |
| Model withdrawn (404) | Mark it as retired, alert the owner, fall back |

- At most 2 retries for one model and 5 attempts for one request.
- After the first part of a stream has been sent, the Gateway never switches models. It ends with a clear error and marks the reply as partial.
- **Pausing a failing account:** if half of at least 10 calls fail within 30 seconds, the account is paused for 30 seconds. One trial call then decides whether it returns.

## Time limits

| Limit | Start value |
| --- | --- |
| Connecting to a provider | 5 seconds |
| Waiting for the first part of a reply | 60 seconds |
| Silence in the middle of a stream | 30 seconds |
| The whole request, with retries and fallback | 120 seconds, set per route |

If the caller leaves, the Gateway stops the model call and records what was used so far.

## Emergency stop

The list of stops is checked in step 5 of every call. A stop therefore works from the next call, without waiting for a new settings version. Running calls finish or are cancelled, as chosen by the person who started the stop.

## Repeated requests

With an `Idempotency-Key`, the first reply is kept encrypted for one hour.

| Second request | Answer |
| --- | --- |
| Same key, same body, first call finished | The first reply again, with no new cost |
| Same key, first call still running | "In progress", try again shortly |
| Same key, different body | Refused |

## When a part fails

| What fails | What callers notice |
| --- | --- |
| Control | Nothing. Settings and reports wait |
| Main database | Nothing. Usage records wait on the queue |
| One Gateway copy | Its running calls fail; new calls go to the other copy |
| Fast store, for a moment | Nothing. Each copy continues from its last known numbers |
| Fast store, longer than 60 seconds | Calls are refused, because budgets and stops can no longer be checked |
| Queue | Nothing. Records wait on the Gateway's own disk |
| Key vault | Nothing for 5 minutes, then calls that need a new secret fail |

## Where these settings are stored

Added to the database design in step 1.01:

- A standard output limit for each project, 8,000 tokens at the start
- The routes each project may call
- The percentage at which a budget moves to its cheaper route, 80 at the start
- A signature on every published settings version, with the name of the key that signed it
