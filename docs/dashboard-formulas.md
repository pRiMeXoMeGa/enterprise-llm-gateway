# Dashboard formulas

One exact meaning for every number. Each formula exists in one place, and every page uses it.

## What is counted

A number covers all requests that:

- started within the chosen period, including its first moment and excluding its last
- were saved before the page's fixed time, so totals do not change while someone moves between pages
- the person is allowed to see
- are not documentation examples or automatic test calls, unless these are switched on

A request belongs to the moment it started, even if it ended in the next period.

## The five results of a request

| Result | Meaning |
| --- | --- |
| Success | The caller received a complete answer |
| Partial | The answer broke off after it had started |
| Failed | No answer, because of a provider or the gateway |
| Blocked | Our own rules refused it: limit, budget, stop, permission or a bad request |
| Cancelled | The caller left before the end |

## Requests and reliability

| Number | Formula |
| --- | --- |
| Requests | All five results together |
| Success rate | Success ÷ (success + partial + failed) |
| Failures | Partial + failed |
| Blocked rate | Blocked ÷ requests |
| Attempts | Every try to reach a model |
| Attempt success rate | Successful attempts ÷ attempts |
| Retry rate | Requests with at least one retry ÷ requests that reached a provider |
| Fallback rate | Requests that tried a fallback model ÷ requests that reached a provider |
| Rescue rate | Successes given by a fallback model ÷ requests that tried a fallback |
| Time lost to fallback | Start of the winning attempt − start of the first attempt |

Blocked and cancelled requests are left out of the success rate, because they say nothing about how well providers work. They are always shown beside it.

## Speed

| Number | Formula |
| --- | --- |
| Total time | From receiving the request to sending the last part |
| Time to first token | From receiving the request to sending the first part; streams only |
| Gateway time | Total time − time spent waiting for providers |
| Model time | Time of the winning attempt |
| Median, p95, p99 | The real value at 50%, 95% and 99% of successful requests |
| Tokens per second | Output tokens ÷ (total time − time to first token); streams only |

- p95 needs at least 20 requests and p99 at least 100. Below that the page says "Not enough data".
- A chart that splits time into stages uses the same requests for every stage, so the stages add up.
- Percentiles are never averaged together. They are always calculated again from the requests.

## Tokens and cost

| Number | Formula |
| --- | --- |
| Input tokens | All input, including tokens from the provider's cache |
| Output tokens | All output, including reasoning |
| Cached share | Cached input ÷ input |
| Cost of an attempt | Each token type × the price on that day, added up. One place: `packages/shared/src/llm_shared/cost.py` |
| Price on that day | The company's contract price in force at that moment; without one, the region's public price |
| Long-request step | Chosen by the input of one request, cached input included; it then prices every unit of that request |
| Exact amounts | Each line is kept with ten decimals, rounded half to even, and the cost is the sum of those lines, so they always add up. Written as plain digits, never with an exponent. Never floating point |
| Amount in another currency | Dollars × the latest rate on or before the day, with two decimals. Only for showing |
| Cost of a request | All its attempts, including failed ones the provider charged for |
| Cost per successful request | Total cost ÷ successes |
| Cost without a price | Number of requests with no known price, shown as a notice, never as $0 |
| Idle cost of our own servers | Real hosting cost − internal rate charged to requests |

## Budgets

| Number | Formula |
| --- | --- |
| Used | Money spent ÷ budget |
| Reserved | Money held for running calls, shown separately |
| Left | Budget − spent − reserved, never below zero |

With no budget, the page says "No budget set". The month-end forecast comes in release 3.

## Shares and tags

| Number | Formula |
| --- | --- |
| Share of spend | Cost of one group ÷ total cost |
| Coverage by requests | Requests with the tag ÷ requests |
| Coverage by spend | Cost with the tag ÷ total cost |

- Requests without a tag appear as "Unattributed", and those without a team as "No team". Groups beyond the top 8 are added up as "Other". Shares therefore always reach 100%.
- Rules for tags are based on coverage by spend, because that is what finance needs.

## Health

| State | Rule, over the last 5 minutes |
| --- | --- |
| Healthy | Attempt success rate of 99% or more |
| Degraded | From 90% up to 99% |
| Down | Below 90%, or the account is paused |
| No data | No traffic and no test calls |

With fewer than 20 real calls, test calls decide.

## Comparing with the period before

- The period before has the same length and ends where this one starts.
- Change = (now − before) ÷ before. If before was zero, the page says "New".
- Changes in percentages are shown in points: from 95% to 97% is "+2 points".

## Time on charts

| Period | One point covers |
| --- | --- |
| 1 hour | 1 minute |
| 6 hours | 5 minutes |
| 24 hours | 15 minutes |
| 7 days | 1 hour |
| 30 or 90 days | 1 day, in the person's time zone |

Empty points are drawn as zero for counts and as a gap for percentages and speeds.

## Rounding

- Money: two decimals from $1 upward, four below that.
- Percentages: one decimal. 100% appears only when it is exact, so 99.97% is shown as 99.9%.
- Values are rounded only for display. Totals are added before rounding.

## Worked example

Ten requests, used later as the first automatic test.

| Requests | Attempts | Result | Cost | Platform tag |
| --- | --- | --- | --- | --- |
| 1 to 5 | 1 each, successful | Success | $0.01 each | Yes |
| 6 | 1, successful | Success | $0.01 | No |
| 7 | First failed, fallback successful | Success | $0.02 | No |
| 8 | First failed, fallback failed | Failed | $0.00 | No |
| 9 | None, budget reached | Blocked | $0.00 | No |
| 10 | None, the caller left first | Cancelled | $0.00 | No |

| Number | Result |
| --- | --- |
| Requests | 10 |
| Success rate | 7 ÷ 8 = 87.5% |
| Attempts | 10 |
| Attempt success rate | 7 ÷ 10 = 70% |
| Fallback rate | 2 ÷ 8 = 25% |
| Rescue rate | 1 ÷ 2 = 50% |
| Total cost | $0.08 |
| Cost per successful request | $0.08 ÷ 7 = $0.0114 |
| Coverage by requests | 5 ÷ 10 = 50% |
| Coverage by spend | $0.05 ÷ $0.08 = 62.5% |

A system that counts attempts as requests would report 70% success here, although 87.5% of the requests that reached a provider were answered.

## What each page shows

| Page | Main numbers |
| --- | --- |
| Overview | Requests, success rate, cost, p95 total time, tokens, budget used, open alerts |
| Requests | One row per request, with its attempts inside |
| Errors | Failures by cause, provider, model and project; failures rescued by fallback |
| Latency | Median, p95, p99, time to first token, gateway time, split by stage |
| Fallback | Fallback rate, rescue rate, time lost, routes that fail most |
| Cost & Tokens | Cost by day, provider, model, type and team; cached share |
| Projects | Cost, requests, success rate and budget for each project, then each team |
| Attribution Coverage | Coverage by requests and by spend, and the callers with the most untagged spend |
| Live Health | State of every provider account and model |
