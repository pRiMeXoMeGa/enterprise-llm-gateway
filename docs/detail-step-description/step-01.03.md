# Step 1.03: Built-in stand-ins for outside services

**Finished:** December 29, 2026 · **Pull request:** [#3](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/3) · **Plan:** [release 1, step 1.03](../build-plan/release-1.md#103-built-in-stand-ins-for-outside-services)

## In one sentence

We built small pretend versions of the outside services the product needs, so that anyone can try the whole product without an AI account, a mail account or a cloud account.

## Why this step was needed

In real use, the product talks to outside services:

- AI providers, such as OpenAI, to get answers
- a mail service, to send emails
- a cloud vault, to keep secret keys safe

Each of them needs an account, and some cost money. A person who just wants to try the product, or a developer who wants to test it, should not need any of that.

So we built **stand-ins**: pretend services that behave like the real ones. It is like a flight simulator. It feels like flying and lets you practise everything, including emergencies, but you never leave the ground.

## What we built

### A test AI model

A small service that acts like an AI model:

- It answers in the same formats as OpenAI: chat, the newer "responses" format, and embeddings (the number lists used for search).
- It can send the answer bit by bit, the way real models do, and it counts tokens.
- The answers are made up, but always the same for the same question, which makes testing easy.

It can also **fail on purpose**, so we can test what the product does when things go wrong:

| Model name | What it does |
| --- | --- |
| `test-slow` | Answers very slowly |
| `test-busy` | Says "too busy, try again later" |
| `test-broken` | Fails with a server error |
| `test-cut-off` | Stops halfway through the answer |
| `test-withdrawn` | Says the model no longer exists |

Any model also fails this way when the message contains a marker such as `[test:busy]`.

### A local mailbox

- Mailpit, a free mail catcher, runs with the product. Every mail the product sends lands there instead of in a real inbox. You can read them all at http://localhost:8025.
- All mail goes through one shared piece of code. Switching to a real mail service later is only a settings change, and a real connection is always encrypted.

### A local secret store

- An encrypted file that keeps secret keys, using strong encryption (AES-256-GCM).
- It is built behind the same simple "put, get, list versions" door that a cloud vault will use. Swapping in Azure Key Vault later, in step 1.14, will not change the rest of the product.
- It refuses to guess. A file changed by hand, a secret moved to another name or a wrong key is rejected.
- Only Control can write to it. The Gateway can only read it.
- Its master key is made at random on the first start.

### A trial notice

The product knows which stand-ins are in use, and the start page shows a notice until they are replaced by real services. The notice shows names only, never addresses or secrets.

### A guard for real use

When the product is set to production, it refuses to start while the test model or the local mailbox is still on. This stops anyone from going live with pretend services by accident. A special setting allows it on purpose, if really needed.

### Example data

One command, `docker compose run --rm example-data`, fills a new, empty copy with the made-up companies, people, projects, teams, budgets and keys from the drawings, plus 30 days of made-up requests. It runs only once, and nobody gets a password. It is handy for seeing the reports with something in them.

## How we know it works

- **107 Python tests pass.** They include:
  - the same set of tests for the local secret store and for a pretend cloud vault
  - normal, step-by-step and failing answers from the test model, read with OpenAI's own official library
  - the production guard, and the setting that allows the stand-ins on purpose
  - a mail that really arrives in the mailbox
  - example data whose costs add up exactly, with customers kept apart
- **By hand, with a fresh copy:**
  - 10 services started.
  - The test model answered.
  - The notice showed through the website.
  - A mail reached the mailbox.
  - A secret saved by Control was read by the Gateway, and the Gateway could not write.
  - Production mode refused the stand-ins.
- **GitHub** now checks all of this too.

You can try the test model yourself, once the product is running:

```bash
curl http://localhost:8010/v1/chat/completions -H "Content-Type: application/json" \
  -d '{"model": "test-chat", "messages": [{"role": "user", "content": "Hello"}]}'
```

## Choices the owner made

- The test model gets its own door (port 8010) until the Gateway can answer in step 1.19.
- The encryption comes from one well-known library, `cryptography`.
- The trial notice is visible to everyone for now, until the real pages arrive in step 1.12.

## Left for later steps

- Step 1.12 must show the trial notice to administrators only, on every page.
- Step 1.19 should send the test model through the Gateway, and may close its own door.
- The mailbox and test model always run, even after real services replace them. A later step may make them optional.
- The local secret store is for one copy of Control only. Two copies writing at the same time could lose a version.

## Where to find it

- Test model: `services/test-model`
- Mail code: `services/control/src/llm_control/mail.py`
- Secret store: `packages/shared/src/llm_shared/secret_store.py`
- Example data: `services/control/src/llm_control/example_data.py`
