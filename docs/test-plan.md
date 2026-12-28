# Test plan

What we test, when, and what must pass before each release. The most dangerous mistakes come first: mixing customers, losing track of money, and data leaving the region.

## Kinds of tests

| Kind | What it checks | When it runs |
| --- | --- | --- |
| Small tests | One rule at a time, such as a price calculation | Every change |
| Database tests | Rules the database enforces, such as customer separation | Every change |
| API tests | Every operation: allowed, not allowed, wrong input | Every change |
| Provider tests | Translation for each provider, using recorded answers | Every change |
| Website tests | Main tasks in a real browser, on computer and phone sizes | Every change |
| Live provider tests | One small real call to each provider | Every night |
| Load tests | Speed and stability under heavy use | Every release |
| Failure tests | Parts are switched off on purpose | Every release |
| Security tests | Scans, plus an outside expert before launch | Every week, and before launch |
| Restore test | A backup becomes a working system | Every three months |

A change is accepted only when everything in "every change" passes. These should finish within 10 minutes, so nobody is tempted to skip them.

## What gets the most attention

### Customer separation

Two test customers with similar data exist in every test. For every operation in the API, customer A tries to read, change and delete something of customer B. Every try must fail. A new operation without this test is refused.

### Money

- The [worked example](dashboard-formulas.md#worked-example) must give exactly the expected numbers.
- Thousands of random calls, with crashes and repeats, must end at the exact same total as a simple count.
- A budget is never passed, not even for a moment, when many calls arrive together.
- Totals agree between the request list, every dashboard and the provider's own usage report.

### Region

- A model outside the region cannot be added or called, also not through fallback.
- The servers cannot reach an address that is not on the list.
- Backups, logs, emails and alerts are checked for where they are stored.

### Roles

Every role is tried against every permission. The result must match the table in [Identity and access](identity-and-access.md#roles-and-access).

## Provider tests

Each provider must pass the same list before it is offered:

- [ ] Normal reply and streamed reply
- [ ] Tools, images and reasoning, or a clear refusal
- [ ] Token counts, including cached and reasoning tokens
- [ ] Every known error becomes the right error code
- [ ] A stream that breaks halfway
- [ ] A slow answer and no answer
- [ ] A withdrawn model
- [ ] Cost equals the provider's own figure

## Load targets

Expected use is about 5,000 requests a day, so these targets leave plenty of room.

| Measure | Target |
| --- | --- |
| Calls at the same time | 200, without errors |
| Steady load for one hour | 20 requests a second |
| Time added by the Gateway | Under 30 ms for 95% of calls |
| Overview page, 30 days | Under 2 seconds |
| Emergency stop | Works in under 10 seconds on every copy |

## Failure tests

Each part is switched off while calls are running. The result must match [When a part fails](architecture/gateway-internals.md#when-a-part-fails).

- [ ] One Gateway copy
- [ ] Control
- [ ] Main database
- [ ] Fast store, for a moment and for longer
- [ ] Key vault
- [ ] One provider, and all providers

## Website tests

- Main tasks: sign up, sign in, second factor, create a key, set a team budget, find a failed request, start an emergency stop.
- Current versions of Chrome, Edge, Safari and Firefox, on a computer and on a phone.
- Keyboard only, screen reader and enough contrast, following WCAG 2.2 level AA.
- Every page from right to left, and with texts 40% longer than English.

## Test data

- Only made-up people, companies and prompts. Never real customer data.
- Test accounts at providers have their own small budget.

## Launch checklist

These repeat the list in the [build order](build-order.md#tests-that-must-pass-before-launch) and show how each one is tested.

| Must be true | Kind of test |
| --- | --- |
| A rescued request counts as one success and two attempts | Small, database |
| Totals match on every page | Website |
| Tagged plus unattributed spend equals total spend | Database |
| Percentages stay between 0 and 100 | Small |
| The same event shows the same local time everywhere | Website |
| A page without traffic says "No data" | Website |
| A budget stops spending at its limit | Load |
| A full provider account causes no failed requests while another has room | Failure |
| An emergency stop works within 10 seconds on every copy | Load |
| Nobody approves their own request | API, database |
| Nothing leaves the region | Failure, security |
| No customer sees another customer | API, database |
| A team budget stops only that team | Load |
| Team totals plus "No team" equal the project total | Database |
| Every page works from right to left | Website |

## When a problem is found

| Level | Example | Rule |
| --- | --- | --- |
| Critical | Customers mixed, data outside the region, wrong money | Stop everything, fix now |
| High | A main task does not work | Fix before release |
| Medium | Works, but with a detour | Plan for the next release |
| Low | Small visual fault | Collect and fix together |

Every fixed problem gets its own test, so it cannot come back unnoticed.
