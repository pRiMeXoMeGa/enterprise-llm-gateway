# Gateway core, security and operations

The gateway should reject a bad request as early as possible, before it costs money.

![Request path in nine steps](../diagrams/request-path.svg)

Retries and fallback both sit in step 6. A fallback model must pass the same access, region and budget rules as the first choice.

See [Gateway inner workings](architecture/gateway-internals.md) for the details and starting values.

## Retries and fallback

- **Retry** rate limits (429), timeouts and server errors, with growing random delays, and follow the provider's `Retry-After`
- **Never retry** 400, 401, 403 or guardrail blocks
- **Skip and fall back** on a retired or missing model (404), without retrying it
- **Circuit breaker** per account, which pauses a failing route and tests it before reopening
- **Fallback settings** at request, project and organization level, recording which one applied
- **Streaming:** switch models only before the first token; after that, send a clear error and mark the reply partial
- **Idempotency key** so a repeated request is not billed twice

## Checks and changes before sending

The gateway can adjust a request to fit a model, for example by changing reasoning effort. Every adjustment must be visible to the caller.

- Compare each request with the model's limits, supported media, tools and reasoning levels
- Let each project choose between adjusting the request and rejecting it
- Return every change to the caller as a warning, and store it with the request
- Never raise reasoning effort or output length without permission, because both can increase cost

## Limits, cost and caching

- Request, token and concurrency limits by key, user, team, project and model
- Budgets with alerts at 50%, 80% and 100%, then block or switch to a cheaper model
- Exact-match cache first; semantic cache later, off by default and never shared between customers

## Security and governance

- Provider credentials in a key vault, with rotation and masked display
- Personal data redaction, secret detection, prompt-injection checks and content moderation
- Prompt logging off, sampled, redacted or full, set per project, with retention rules
- Tamper-evident audit log with export to security monitoring tools
- Data kept inside each region, encryption at rest and in transit, private networking
- Evidence to support SOC 2, ISO 27001, ISO 42001, GDPR, HIPAA and EU AI Act reviews

## Observability and operations

- OpenTelemetry traces, with one child span for each provider attempt
- Median, p95 and p99 latency, first-token time and the gateway's own overhead; averages alone hide slow requests
- Alerts to email, Teams, Slack or an on-call tool
- Several gateway instances, health checks, disaster recovery and tested backups
- Settings versioned and promoted from development to production with approval
