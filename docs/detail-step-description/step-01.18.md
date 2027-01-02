# Step 1.18: API keys and tokens

**Finished:** January 1, 2027 · **Pull request:** [#116](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/116) · **Plan:** [release 1, step 1.18](../build-plan/release-1.md#118-api-keys-and-tokens)

## In one sentence

A company's applications can now prove who they are to the Gateway, with a key made in the website or a short-lived token from their own cloud, and a key lists exactly the models it may use.

## Why this step was needed

Until now the Gateway refused every call, because it could not know who was calling. Before it may pass a question to a model, it must know the company, the project and the team the call counts for, and the person or application behind it. This step gives it that, without a database login and without ever waiting for Control.

## What we built

**Keys, shown once.** A key is made in the new API keys page for one project, and optionally one team. It lasts until a chosen day, at most a year ahead. The whole key is shown once, right after it is made, with a button to copy it. After that nobody can see it again, not even an administrator, because Control keeps only a fingerprint of it, with its start and its last four letters so people can tell keys apart.

**Keys that say where they belong.** Every key starts with `gw_` and the name of its region, such as `gw_uae_`. A key from another region is told so at once, without being looked up.

**Limits on a key.** A key can be limited to some of its project's models, and to some addresses or ranges of addresses. A call from any other address is refused, and written down.

**Replacing without stopping.** Replacing a key gives a new key with the same settings. The old key goes on working for a chosen number of hours, between 1 and 168, so the application can switch over. Revoking stops a key within seconds.

**Stopping within seconds.** The Gateway knows keys only from the settings Control sends it. So when a key is revoked, when its owner is suspended, or when its project is archived, the next version of the settings leaves the key out, and the next call with it fails.

**Who may do what.** Developers make and manage only their own keys, in their own projects. A project admin manages the keys of their project. An organization admin manages them all, and may make keys for service accounts. Making or replacing a key asks for a fresh code from the authenticator app first. Every change leaves an entry in the audit log.

**Tokens, for applications in a cloud.** An application that runs in a company's own cloud can skip keys altogether. It shows a short-lived signed token from its cloud. The Gateway accepts it only if it matches an approved workload identity of a service account, comes from an issuer on the region's list, is signed with one of that issuer's keys, and lasts at most a day. A token can name a team of its project for the call to count for.

**The list of models.** `GET /v1/models` shows what a key may use: models of its project, not retired, and served here. That is the same list an application sees with the official OpenAI library. One model can be looked up by its name too.

## How we know it works

- Control: a key is shown once and kept only as its fingerprint, in the settings and in the audit log. A key needs a model of its own project, real addresses and an end within a year. Developers see and change only their own keys, and project admins only those of their project. A replaced key works for its overlap, and a revoked one leaves the settings at once. A suspended owner or an archived project takes a key out.
- Another company can never list, replace, revoke or make keys in a company's projects.
- Every key change leaves exactly one audit entry; replacing leaves two, one for the new key and one for the old.
- The Gateway: a known key names its company, project, team and owner. A key of another region, an unknown key, a key past its end, and a key left out of the next version are all refused. Addresses are checked for both kinds of address.
- Tokens: a token of an approved workload works, with both kinds of signature. It is refused for another audience, another subject, a wrong signature, a life over a day, an end in the past, no end, or an issuer or key address not on the region's list. Its keys are fetched once, not for every call.
- The model list shows exactly what a key may use, also for a key limited to one model. The official OpenAI library lists the models, reads one, and gets the right error for a wrong key.
- Nine mistakes were made in the new code on purpose, one at a time, such as skipping the region check or publishing revoked keys. A test caught each one.
- The website: the page makes a key, shows it once, replaces and revokes, on a phone and on a computer, and passes the accessibility check.
- On the real product, started with one command: a key made in the website lists the project's models with the official OpenAI library.

## What the review found

A separate reviewer checked the step and tried to break it. Keeping companies apart held up: another company's keys cannot be seen, changed or made, and no key or token reached a log, a trace, an error or the audit log. It found these, and each was fixed with a test:

- **An issuer that was down was asked for every call.** When a company's cloud did not answer, every token call asked it again and waited up to 5 seconds. Fifty calls arriving together asked it a hundred times. Now it is asked at most once a minute, one question at a time, and the answer must come whole within 5 seconds and be small.
- **A server error for a platform owner.** A platform owner who is not a member of the company could try to make a key and got a server error. Now they are told to make one for a service account, and the page does not offer it.
- **Replacing skipped the checks.** A key could be replaced in an archived project, or keep a removed team. Now a replacement is checked as a new key is.
- **A key of a removed team** went on working and counting for that team. Now it stops.
- **Buttons for people who may only read.** An auditor saw Replace and Revoke, which would only be refused. Now those buttons show only to people who may use them.

**Decided afterwards by the owner:** a developer may give a key only a team they are in, because the key's usage counts for that team. An admin who manages all keys of a project may still choose any of its teams. The page offers each person only the teams they may choose. Someone who leaves a team keeps the keys they made with it, and their usage still counts for that team until they end; later, admins will get a list of such keys.

## Where to find it

- Keys in Control: `services/control/src/llm_control/api_keys.py` and `api_keys_api.py`
- What is sent to the Gateway: `services/control/src/llm_control/publisher.py`
- Finding the caller: `services/gateway/src/llm_gateway/call/identify.py`
- Tokens: `services/gateway/src/llm_gateway/tokens.py`
- The model list: `services/gateway/src/llm_gateway/models.py`
- The website page: `web/admin/src/pages/keys.tsx`
