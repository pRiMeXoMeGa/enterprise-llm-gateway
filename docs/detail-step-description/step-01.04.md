# Step 1.04: One safe door into the database, the region lock and the change log

**Finished:** December 29, 2026 · **Pull request:** [#4](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/4) · **Plan:** [release 1, step 1.04](../build-plan/release-1.md#104-database-access-region-lock-and-audit-writer)

## In one sentence

We made sure that every piece of code reaches the database through one guarded door, which keeps each company's data apart, writes down every change, and refuses to run if anything points outside the product's region.

## Why this step was needed

Three of the product's strictest promises are built here:

1. **Companies stay separate.** Company A must never see or change company B's data.
2. **Data stays in its region.** A copy running in the UAE must never send data to a server in another country.
3. **Every change is written down.** Who changed what, when, from where, and what it looked like before and after.

It is much safer to build these once, in one place, than to hope every later piece of code remembers them.

## What we built

### One door into the database

Think of a building with a single guarded entrance. Before anyone goes in, the guard asks: "Which company are you working for?" The guard then hands out a key that opens only that company's rooms.

That is what the database layer does:

- **There is no way in without naming a company.** The code refuses even to try.
- The database itself also enforces the rule. Each row carries its company number, and the database shows only the rows of the named company. Even a mistake in our code cannot show another company's data.
- **The company is forgotten after each visit.** Connections are reused for speed, so this matters. The next visitor starts with nothing.
- **There are two kinds of visits:** "read only", and "make a change". A visit that makes a change must also write a change log entry, or the change is cancelled.
- **A few jobs work across the whole region,** not for one company, such as the start check. Each one is named in a short list, together with the logins allowed to do it. Nothing else can work across companies.

A test reads all the product code and fails if anything except this door talks to the database directly. That was the step's "done when" goal.

### The change log (audit)

Every change writes one entry with:

- who did it, and from which IP address and sign-in session
- what was changed, and why
- the value before and the value after

The change and its entry are **saved together, or not at all**:

- If the change fails, there is no entry.
- If the entry fails, the change is undone.

Anything that looks like a secret or a prompt is removed from the entry, the same way the logs do it. Each entry also carries a fingerprint of the one before it. If anyone deletes or edits an old entry, the chain breaks and it shows.

### Region files and the region lock

There is one settings file for each region: `uae`, `eu`, `india` and `us`. Each one holds:

- the region's name, web address, time zone, currency and language
- the approved data center locations
- the approved addresses of AI providers in that region, such as OpenAI's regional address for the UAE

When the product starts, every part checks itself against its region file:

- **It stops if anything points outside the region**, such as a database, mail server or memory store at a foreign address. Names inside the product's own private network are always allowed.
- **It stops if the database was set up for another region**, or for another web address.
- **The first start writes the region into the database**, with a change log entry. Later starts compare against it.
- **In production, the web address must match the region file.**

### Small shared helpers

- **Pages of results:** lists come in pages of 50 rows, at most 200. A bookmark (called a cursor) gets the next page.
- **Protection against overwriting someone else's change:** when two people edit the same thing, the second one is told "someone changed this since you opened it", instead of quietly overwriting it.
- **IDs that sort by time:** new records get IDs (UUID version 7) that line up in the order they were made.
- **One shape for every error:** each error has the same shape, with a request number that can be traced. Wrong input gets a message for each field, but never repeats the value that was sent. Unexpected failures never show internal details.

### A fix in the API file

Some commas in the API file were read the wrong way and split two descriptions in half. They are fixed now, and a new check catches this kind of mistake.

## How we know it works

- **193 Python tests pass.** New ones prove that:
  - **without a company named, every customer table looks empty,** for every login
  - **company Northwind cannot see, change or add rows for company Falcon,** and cannot write change log entries for it (both names are made up)
  - **a failed change leaves no log entry,** a failed log entry undoes the change, and a change without a log entry is undone
  - **the company does not stay on a reused connection**
  - **a wrong region stops the start:** an unknown region, a foreign address, a database of another region, or an unlisted location
- **The 100 database, 34 API and 6 provider checks pass.**
- **By hand, with a fresh copy:**
  - All 8 services started.
  - The region was written once, with its log entry.
  - A restart passed the check.
  - Starting with the wrong region was refused, and nothing was written.

## Choices the owner made

- **How code talks to the database:** ordinary connections, shared through a pool from a library we already had. No new library was added.
- **The region file is the outer fence.** The platform owner may switch on only the locations the file lists.
- **Address matching is exact.** An address must match a name in the file exactly, or end with a listed ending such as `.uaenorth.inference.ml.azure.com`.

## Left for later steps

- Step 1.09 may add only locations that are listed in the region file.
- Control holds the powerful platform login for the start check. Step 1.09 must use it only inside the named region-wide jobs.
- The web addresses in the region files are examples, such as `uae.example.com`. A real deployment brings its own file.
- The Gateway gets its own error shape, with a "should I retry?" hint, in step 1.19.

## Corrected after an independent review

A separate check on December 30, 2026 found one gap here. A single word without dots, such as `postgres`, counts as a name inside the product's own network. But a number such as `134744072`, or `0x8080808`, is also one word, and computers read it as the public address 8.8.8.8, outside the region. Now a word made only of a number is checked as the IP address it really is, and refused unless it is the computer itself. A test proves it.

## Where to find it

- The database door: `services/control/src/llm_control/database.py`
- The start check: `services/control/src/llm_control/region_check.py`
- The region files: `packages/shared/src/llm_shared/regions/`
- The shared helpers: `packages/shared/src/llm_shared/` (`pages.py`, `etag.py`, `ids.py`, `errors.py`)
