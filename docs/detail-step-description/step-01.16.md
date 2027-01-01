# Step 1.16: Prices, exchange rates and calculator

**Finished:** January 1, 2027 · **Pull request:** [#113](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/113) · **Plan:** [release 1, step 1.16](../build-plan/release-1.md#116-prices-exchange-rates-and-calculator)

## In one sentence

A company can now see every price it pays, change a price from a date without changing the cost of anything already asked, and try out what a model would cost before choosing it.

## Why this step was needed

In step 1.15 a model got its first price, approved by two people. But prices change: a provider lowers them, a new contract is signed, a long question costs more than a short one. If a new price changed the cost of questions already asked, last month's bills would move. This step makes prices a history: each price has a start, the old one ends where the new one starts, and an approved price never changes again.

## What we built

**The Prices tab.** On the Models page, next to the models and the provider accounts:

- **Price of one million tokens:** each model the company may use, with its price for input, input from the provider's cache, and output, and since when it holds.
- **Waiting for a second person:** prices that someone proposed. Another person who may set prices approves or declines them. Declining needs a reason, which goes into the audit log. The person who proposed a price may take it back, but never approve it.
- **What would it cost?** Choose a model, the requests a day and the tokens in and out. The server works out the cost of one request and of a day, exactly.
- **Change a price:** choose a model, type the new price and when it starts, and give a reason. It waits for a second person. A price that starts today starts when it is approved. A price can never start in the past.
- **Earlier prices:** every approved price, with its dates.
- **Export and Import:** all prices as a spreadsheet file. An imported file only proposes prices, and a second person still approves each one. If one line is wrong, nothing is saved, and the message names the line.

**One formula for cost, in one place.** Each unit (tokens in, tokens from the cache, tokens out, and so on) is multiplied by its price, and the results are added up. The calculator uses it now, and the usage records will use the same code from step 1.23. Money is never a floating-point number: the formula works with exact decimals and keeps ten of them.

**Long questions, as the providers charge them.** Some models cost more once a question is longer than, say, 200,000 tokens. We checked the price pages of OpenAI, Anthropic and Google: all three then charge every token of that question at the higher price, the answer too, and not only the tokens over the limit. Our formula does the same.

**Contract prices first.** A company may have its own contract price for a model. Then that one is used, and the region's public price only when the company has none.

**Exchange rates, for showing.** The platform owner enters exchange rates by hand on the region's Models and prices page. A company whose currency is not the US dollar then also sees amounts in its own currency, with the latest rate on or before the day. Costs themselves always stay in US dollars.

**The cost of our own servers.** For a model that runs on the company's own servers, someone who may set prices can enter what the servers cost for a time. It is kept apart from the internal rate that requests are charged, and the two are never added together, so the idle cost can be shown later.

## The owner's choices

No new question was needed for this step. The owner's choice from step 1.15, that one person proposes a price and a second approves it, holds for every price here too.

## Choices made along the way

These are easy to change later, and are written down in the [decisions](../decisions.md):

- The long-question rule above, as the providers charge it.
- A company's contract price comes before the public price.
- Costs are kept with ten decimals, rounded half to even. An amount in another currency is shown with two.
- **No automatic price updates from providers' websites yet.** That would be a new outside service, which needs the owner's approval. Importing a file does the same job for now.
- The person who proposed a price may take it back.

## Each role sees only what it may use

Everyone who may read prices sees the Prices tab and the calculator, and may export the prices. Only people who may set prices see Change a price, Import, Approve and Decline. Exchange rates are on the platform owner's region page only.

## Keeping customers apart

One company never sees or changes another company's contract prices, proposals or server costs. A test tries it for each of them, and fails: approving or declining another company's price gives "not found", the calculator does not use another company's contract price, and a server cost cannot be entered for another company's model. Public prices of the region are, as before, seen by every company.

## What the review found

A separate reviewer checked the step and tried to break it. The money formula, the long-question rule, keeping companies apart and the two-person rule held up. It found these, and each was fixed with a test:

- **Amounts in a strange form.** A free price or a very small cost came back as "0E-8" or "1.000E-7", and the page showed "$1.000E-7", which reads like one dollar. Now every amount is written as plain digits.
- **A broken file crashed the import.** A very long value, old Mac line endings, or a hidden control character in a file, or in a reason for declining, gave a server error. Now they get a plain message that names the line.
- **An imported end date was dropped.** A contract price that should end in June would have gone on for ever. Now the import keeps the end.
- **Line numbers.** Some errors did not name their line, and empty lines made the numbers wrong. Now every wrong line is named by its line in the file.
- **A page address changed by hand** gave a server error on two new lists. Now it gets a plain message.
- **Hosting costs could overlap**, which would count the same time twice. A database change now refuses that.
- **The lines of a cost did not always add up** to the total, by a tenth decimal. Now the total is the sum of the lines as they are kept.
- A test was missing for "two approved prices never overlap". It is there now. The code already refused it.
- Three small differences between the API file and the code were corrected.
- A failed export now says so, and an export of hosting costs comes in parts when it is very large.

## How we know it works

- Tests of the formula, worked out by hand to the last decimal: the example on the Prices page (5,000 requests a day of 1,200 tokens in and 300 out is $27.00), long questions just under and just over the step, rounding, a unit without a price (shown as "not known", never as $0), and a very large day at a very precise price.
- Tests of every operation: the calculator, a price change that starts on its date while an earlier moment keeps the old price, declining and taking back, files in and out (a value that a spreadsheet would run as a formula is kept as text), exchange rates and server costs.
- The check that every change leaves exactly one audit entry now covers declining, importing, exchange rates and server costs.
- Browser tests of the Prices tab on phone and computer, including accessibility in light and dark.
- The walk-through of the real product now also opens the Prices tab and checks that the server works out the day at $1.20.

## Left for later steps

- Prices of the region's public list can be proposed, approved and declined through the API, but the region page has no buttons for them yet.
- The "last month this model cost…" line in Change a price needs usage, which comes in step 1.23.
- Automatic price updates, if the owner wants them.
- Server costs have no page of their own yet. They are entered through the API, and the idle cost is shown with the reports.

## Where to find it

- The formula: `packages/shared/src/llm_shared/cost.py`
- Database change: `database/migrations/versions/0009_hosting_costs.py`
- Control: `services/control/src/llm_control/prices.py` and `prices_api.py`
- Pages: `web/admin/src/pages/prices.tsx`, and exchange rates in `region-models.tsx`
- Tests: `packages/shared/tests/test_cost.py`, `services/control/tests/test_prices.py`, `web/admin/e2e/prices.spec.ts`
