# Step 1.15: Model catalog, abilities and retirement

**Finished:** January 1, 2027 · **Pull request:** [#112](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/112) · **Plan:** [release 1, step 1.15](../build-plan/release-1.md#115-model-catalog-abilities-and-retirement)

## In one sentence

A company can now pick a model from one of its provider accounts, let the product try out what that model can really do, give it a price that a second person approves, and let one project try it first.

## Why this step was needed

Step 1.14 connected provider accounts, but an account is only a door. Behind it are many models, and they differ a lot: some can read pictures, some can call tools, some answer in a fixed format, some are about to be switched off. Before the gateway sends a single question to a model, the company must know what the model can do, what it costs, where it answers from, and who may use it.

## What we built

### The words

- The **catalog** is the list of models the region knows about. It belongs to the whole region, not to one company.
- A **connected model** is one model from the catalog, reached through one of the company's accounts.
- A model's **abilities** are what it can do: chat, streaming, tools, pictures, documents, a fixed answer format and thinking levels.

### The catalog comes with the product

Each release of the product brings a file with the models it knows, and what each could do from which day. When Control starts, it adds what is missing from that file. It never overwrites anything, so a change the platform owner made stays. Abilities have dates, so a question asked last month keeps the meaning it had then.

If the database cannot be reached when Control starts, Control still starts, says it is not ready, and tries again every ten seconds.

### Finding models

Open **Models**, then **Models and routes**, then **Add a model**. Choose an account. The product asks the provider which models the account offers, and compares the answer with the catalog and with what the company already uses. Each model gets a word:

- **Can be added:** in the catalog, and chosen for this company.
- **In use:** already connected.
- **New:** the catalog does not know it.
- **Not for your company:** in the catalog, but the platform owner has not chosen it for this company.
- **Not yet:** a kind of model, such as speech, that a later release supports.
- **Missing:** connected before, but the account no longer offers it.

### A new model goes through the platform owner

A company administrator cannot add a model the catalog does not know. The platform owner first checks the provider's documents, then adds the model on the new **Models and prices** page of the region, and chooses which companies may use it. Then the company's administrator can connect it. This keeps the rule that the platform owner decides which models each company may use.

### Trying out what a model can do

When the administrator picks a model, the product does not simply believe the provider's list of features. It sends a few small, real questions and keeps the results:

- **Chat:** "Say OK."
- **Streaming:** does the answer arrive in pieces, and how soon do the first words come?
- **Tools:** can it ask to use a made-up tool?
- **Pictures:** it gets a tiny red square, made by the product itself, and must say "red".
- **Documents:** it gets a tiny PDF with one word in it, and must find that word.
- **Fixed answer format:** must it answer in the exact shape asked for?
- **Thinking levels:** does it accept a setting for how hard to think?
- **Sound and speech** is marked "Planned for release 2".

For an embedding model, the product asks it to turn one short text into numbers, and counts them.

The longest input is taken from the provider's documents, not tested. A real test would mean sending a very long text, which costs money every time.

Each model's page shows the results, with a **Test again** button.

### A model needs a price, and two people

A model cannot be used without an approved price. Someone who may set prices, usually a finance admin, proposes it: on the **Add a model** page, or later on the model's own page. A **second** person who may set prices must approve it. Nobody can approve their own proposal. A price starts at the moment it is approved, never in the past, and the price before it ends at that same moment. All amounts are kept as exact decimal numbers, never rounded.

Only a platform owner may make someone a finance admin, and a platform owner belongs to no company. So the region's **Organizations** page now has a small **Finance admins** box: choose the company and one of its people, and make them a finance admin. A company needs two of them before its first price can be approved.

The full Prices page, the price history, importing prices and the calculator come in step 1.16.

### Who may use it

A model starts in one of these states:

- **Preview:** only the projects chosen may use it.
- **Approved:** every project with a route to it may use it.
- **Blocked:** nobody may use it.
- **Retired:** the provider withdrew it.

A model can be switched to Preview or Approved only when it has an approved price, answers from a place approved for the region, comes through an account the region allows, and is not retired. The server checks all of this on every change, not only the website.

A project's permission to use a model can have an end date.

### When a provider withdraws a model

If the provider answers that a model no longer exists, the product marks it **Retired** at once, writes this in the audit log, and sends an email to the owner of the account. A retired model stays retired: nobody can switch it back on.

### "This computer", for trying the product

The test model runs on the same computer, so it answers from "this computer". A copy for trying the product now approves that place by itself at its first start, with an entry in the audit log. A real copy never has it.

## Each role sees only what it may use

- **Organization admins** find, test and connect models, choose their state and which projects may use them. They do not set prices.
- **Finance admins** propose and approve prices. They see the models, but cannot change them.
- **Developers, analysts and auditors** see the connected models and what they can do, and change nothing.
- **The platform owner** adds models to the region's catalog, chooses which companies may use each one, and makes people finance admins.

## Keeping customers apart

Every new operation is tested with company A trying to read, change or remove a connected model, a project's model or a price of company B. Every try fails, as if B's records did not exist. Company A cannot connect a model that the platform owner chose only for B.

## What the review found

A separate reviewer checked the step and tried to break it. It found these, and each was fixed with a test that failed first:

- **The most serious:** a company administrator could connect a model under the catalog entry of another one. For example, a model the company was never allowed could come in as an allowed model, and be charged at that model's price. Now the name at the provider must be exactly the name in the catalog, and it cannot be changed to another one later.
- Abilities could be recorded from a day in the past, which changed what requests already made had meant. Now they start now or later.
- An end date for a period of abilities was accepted, then quietly dropped. Now it is refused: the next period ends it.
- A price step larger than the database can hold caused a server error. Now it gets a plain message.
- The platform owner could change a model's provider, kind or name while companies had it connected. Now that is refused while it is in use. A new database function says only whether any company uses the model, and nothing else about them.
- A model's name could contain a line break, and then the mail about its retirement could not be sent. Now such a name is refused.
- Two tests of the same model at the same moment could each send the mail about its retirement. Now only the test that retired it sends the mail. This one was fixed in the code, but not shown with a test, because two calls at exactly the same moment cannot be made reliably in a test.

## How we know it works

- Python: 31 new tests for the catalog, finding models, abilities, states, prices and retirement, plus the check that every change leaves exactly one audit entry, and the separation tests.
- Website: unit tests for states, prices and test results, 14 new browser tests at computer and phone sizes, and accessibility checks of the new pages.
- The full product journey, on a fresh copy, now goes on after the test model is connected: the administrator finds test-small, which the catalog does not know; the platform owner adds it and chooses it for the company; the administrator tests it and lets "Customer help" try it first; the platform owner makes two of the customer's people finance admins; one proposes a price; the other approves it; the administrator switches the model to Preview. All in the website, with no change to code.

## Left for later steps

- **Routes**, the names applications call, come in step 1.24. The Models page says so.
- The **usage columns** (last 24 hours, attempts that worked, slowest 5%, cost) say "No data" until usage is recorded in step 1.23.
- The **Prices** tab and the full price pages come in step 1.16. The region's public prices can be proposed and approved in the API, but have no button yet.

## Where to find it

- Database change: `database/migrations/versions/0008_model_catalog.py`
- Control: `services/control/src/llm_control/models.py`, `models_api.py`, `abilities.py` and `catalog_file.py`
- The catalog of this release: `services/control/src/llm_control/data/catalog.toml`
- Website: `web/admin/src/pages/catalog.tsx` and `region-models.tsx`
- Tests: `services/control/tests/test_models.py`, and `web/admin/e2e/models.spec.ts`
