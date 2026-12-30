# Step 1.02: The basic frame and one start command

**Finished:** December 29, 2026 · **Pull request:** [#2](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/2) · **Plan:** [release 1, step 1.02](../build-plan/release-1.md#102-project-layout-settings-and-one-start-command)

## In one sentence

We built the empty frame of the whole product, so that anyone can start every part of it on their own computer with one command and without any outside account.

## Why this step was needed

Before you build rooms, you need the foundation, the walls and the electricity. This step is that foundation. Nothing useful happens yet. No AI question gets an answer until step 1.19. But every later step can now add its piece to a frame that already starts, checks itself and reports problems clearly.

## What we built

### The main parts

The product is split into a few parts, each in its own folder:

- **Gateway:** will pass questions to AI models. It has no way into the database at all, on purpose, so a problem there cannot leak stored data.
- **Control:** sign-in, settings and reports. Two helpers live inside it. The Worker does jobs in the background, and Reporting builds the reports.
- **Shared:** code that more than one part uses, such as reading settings.
- **Website:** the pages people will use. For now it is only a start page. All its words come from a language file, so it can be translated later, and its layout also works for languages written from right to left.

### One start command

`docker compose up --build --wait` starts everything:

- the database (PostgreSQL 18)
- a fast memory store (Valkey 9), which saves to disk so nothing is lost on restart
- the Gateway, Control, the Worker and the website

Safety comes built in:

- The programs run as ordinary users, never as administrators.
- They cannot change their own files.
- They are reachable only from your own computer.

### Settings that check themselves

- Every setting is checked when the product starts.
- If something is wrong, the product stops and says exactly what, in plain words. For example: "VALKEY_PORT must be a whole number (got 'abc')." All problems are listed together, not one at a time.
- The file `.env.example` lists every setting, with a comment and a value that already works.

### Secrets made at random

There are no fixed passwords anywhere. On the first start, a small helper creates random passwords and keys, and keeps them in a protected place. Each part can read only its own secrets. Later starts keep the same secrets.

### The database

- Every change to the database is a numbered, saved step, called a migration. That makes it easy to repeat and to check.
- Each part signs in to the database with its own login. There are six logins, each with its own random password and only the rights it needs.

### Health checks

Every part answers two simple questions: "Are you alive?" and "Are you ready to work?". This lets the system notice when something is stuck.

### Logs without secrets

Every log line is labelled with the request it belongs to, so a problem can be traced. A filter removes prompts, AI replies, keys, tokens and passwords, both by their name and by their look. This also covers error reports.

### Automatic checks on GitHub

Every time code is sent to GitHub, it runs these checks by itself:

- the code's format and types
- all the tests
- the database and API checks
- a search for leaked secrets in the whole history
- a scan of the libraries and images for known weaknesses
- a full start of the product

None of these needs a secret or a paid account, so a copy of the repository gets green checks without any change.

### Documents

- `CONTRIBUTING.md` explains how to work on the product.
- `SECURITY.md` explains how to report a weakness privately.
- Private reporting of weaknesses was switched on in GitHub.

## How we know it works

- **On GitHub:** all four groups of checks pass.
- **On our own computer:**
  - 44 Python tests pass.
  - 3 website tests and 4 browser tests pass, at computer and phone sizes.
  - The 100 database, 33 API and 6 provider checks from step 1.01 still pass.
- **By hand:**
  - A fresh start brought up all 8 services.
  - A second start kept the same secrets.
  - A wrong setting stopped the Gateway with a plain message.
  - No service ran as an administrator.
  - A made-up key and prompt written into a log came out removed.

## Choices worth knowing

- **Library versions:** we use only versions that have been out for at least 7 days. Brand-new releases sometimes carry mistakes or even planted code. The tool for the website enforces this by itself.
- **The website image:** its base contained old parts with known weaknesses. We update them while the image is built.
- **The secret search tool** runs from its official release, because its ready-made GitHub action needs a paid license for companies.

## Left for later steps

- All parts share one password for the memory store. Step 1.17 should give each part its own.
- In a real deployment, the database owner should not be a superuser.
- The website is only a start page. Step 1.12 builds the real frame, the menu and the fonts.
- The database library's faster mode does not work on Windows. Step 1.04 had to pick another way. It did.

## Where to find it

- The start file: `compose.yaml`, and the settings list: `.env.example`
- Settings code: `packages/shared/src/llm_shared/settings.py`
- The automatic checks: `.github/workflows/`
- How to work on it: `CONTRIBUTING.md`
