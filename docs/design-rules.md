# Design rules

Rules that keep the gateway's figures trustworthy and its controls effective.

The exact formulas are in [Dashboard formulas](dashboard-formulas.md).

## Counting requests and errors

- Report the result the user received separately from the result of each attempt.
- Keep one error record per attempt, with a unique ID.
- Count successes directly. Never calculate them by subtracting errors.
- Report the share of failed requests that fallback rescued.
- Mark a withdrawn model as retired after the first such error, skip it, and alert the owner.
- Store the provider's status code and the gateway's status code as separate fields.
- Use clear error types: model retired, rate limited, timeout, sign-in failed, guardrail block, provider outage.
- Group errors by cause and count them over the whole period, not only the latest rows.

## Time and latency

- Store every time in UTC, convert it once on display, and test the conversion.
- Fill intervals without traffic with zero, so time axes stay even.
- Plot only measured percentiles. Never estimate one from an average.
- Measure the first chunk itself, and keep it separate from total model time.
- Use the same set of requests for every stage of a latency breakdown.
- Freeze an as-of time while a person moves between pages, so totals match.

## Cost and usage

- Always show an Unattributed row, so shares add up to total spend.
- Measure tag coverage by requests and by spend, and base enforcement on spend.
- Hide a forecast until there are 14 full days of data.
- Test usage capture for each provider, including cached and reasoning tokens.
- Show input cost with its cache parts nested inside it, so they are not added twice.
- Name every automatic change to a request and return it as a warning.

## Health and quality

- Show "No data" when there is no traffic, and run test calls to check health.
- Compare providers only above a minimum sample size and success rate.
- Calculate each percentage in one shared place, with a 0 to 100 range test.
- Require a finish reason and a region from every provider adapter.

## Administration

- Log reads and writes, and show writes by default.
- Save budgets on the server, and say "No budget set" when there is none.
- Keep people and applications on separate accounts.
- Never show internal endpoint names or developer notes to users.

## Languages

- Keep every website text in a language file, never in page code.
- Use start and end in layouts, never left and right.
- Show an error by its code, so its text can be translated.

## Architecture

- Run the gateway and the monitoring service separately, so a slow report cannot delay a model call.
- Keep only secrets in the key vault. Keep prices and capabilities in a versioned database.
- Read dashboards from the request records at first. If summary tables are added later, build them in 15-minute steps and alert when a job is late.
- Share cache state between gateway instances.
