# Step 1.14: Provider accounts and secrets

**Finished:** January 1, 2027 · **Pull request:** [#111](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/111) · **Plan:** [release 1, step 1.14](../build-plan/release-1.md#114-provider-accounts-and-secrets)

## In one sentence

A company can now connect an AI provider in the website: it types the provider's address and key, the product checks both with one small call, keeps the key locked away where nobody can read it again, and changes it later without stopping a single running request.

## Why this step was needed

Before this step the product had people, companies and projects, but nothing to talk to. To answer questions, the gateway needs to know which AI services a company uses, where they are, and which key opens them. Those keys are among the most valuable things the product holds: anyone with one can run up the company's bill. So this step is mostly about keeping them safe.

## What we built

### The words

- A **subscription** is a contract with one provider, such as "our OpenAI contract".
- An **account** is one way into it: an address and a key. A company can have several accounts in one subscription.
- A **secret** is the key itself.

### Adding an account

Open **Models**, then **Provider accounts**, then **Add an account**. Choose the provider, give the account a name and an owner, type its address and, if it needs one, the key. Then press **Test and save**.

Before anything is saved, the product makes one small call to the provider: it asks for the list of models. This costs nothing and uses no tokens. Then:

- If it works, the account is saved and **switched on**.
- If the provider refuses the key, the account is saved but **switched off**, so the person can fix the key and try again.
- If the region does not list the address, the account is saved but switched off, marked **Not allowed here**, and no call goes there at all. For example, the UAE copy lists `ae.api.openai.com`, which keeps data in the UAE. The worldwide `api.openai.com` is not on its list.

Because adding an account is a sensitive change, the website asks for the six-digit code from the person's app first, unless they gave one in the last 10 minutes.

In this release, the test model, OpenAI and servers of the company's own can be connected. Anthropic, Azure Foundry, Amazon Bedrock and SageMaker are shown, marked "Comes later", until step 1.21 adds them.

### A key can be saved, never read back

The key goes straight into the secret store. The database keeps only where it is and its last four characters, so the list can say "ends in 4f2a". No page, reply, log line, error or audit entry ever contains the key. A test types a made-up key, then searches every reply, the logs, the database, the audit log and the store's file for it, and finds it nowhere.

### Changing a key in three moves

Keys should be changed regularly: every 90 days at the latest. The list shows **Change now** when that day comes. Click the account, type the new key, and press **Test and switch**:

1. **Test the new key.** One small call with it. If the provider refuses it, nothing changes and the old key stays in use.
2. **Switch over.** New requests use the new key. The old one is kept for a little while.
3. **Remove the old one.** Ten minutes later, the product switches the old key off in the store. By then every request that started with it has long finished, because the gateway keeps a key in memory for at most five minutes.

A test does exactly this while several requests are running all the time. Not one of them fails.

### Going back to an earlier key needs a second person

If a new key turns out to be wrong, a company can go back to an earlier one. This needs a reason, and it must be done by someone other than the person who saved that key. Then nobody can quietly bring back a key that was taken away for a reason. This works in the API now; the website will get a button for it later.

### No back door into the company's own network

An address field that the product then calls is a classic way to attack a company: an attacker types the address of an internal system, and the product calls it for them. So:

- An address inside a private network, such as `10.0.0.5` or `localhost`, is refused, unless the account is marked as **our own server**.
- The cloud machine's own key service (such as `169.254.169.254`) is refused always, even for our own servers, because it hands out the machine's own credentials.
- A provider must be named, not given as a bare number, because a number hides where the calls go.
- Just before every call, the product looks up the name and checks **every** address it leads to. Then it calls exactly the address it checked, so the name cannot be switched to an internal address in the moment between the check and the call.
- The product never follows a redirect, so a provider cannot send it on somewhere else.
- A model server of our own, such as Ollama, must be named in the region file first. No other name inside the network is allowed, so nobody can point the product at its own database.
- When someone changes an account's address, its saved keys are taken away. They must type the key again for the new address, so nobody can move an account and make the product send its key to a machine of theirs.
- Calls always go over an encrypted connection. Only a server of our own that needs no key may be reached without one, and a key is never sent that way.

### Azure Key Vault

On a test computer, keys sit in an encrypted file. A real deployment can now keep them in **Azure Key Vault** with one setting. The product signs in to the vault with the machine's own managed identity, so no vault password exists anywhere. The Gateway may only read keys; only Control may write them, which is why Control is the one that removes old keys.

## Each role sees only what it may use

- **Organization admins** add accounts, test them, switch them on and off, and change keys.
- **Security admins and auditors** see the accounts and the last four characters of their keys, but change nothing.
- **Everyone else** does not see the Provider accounts tab. The server refuses them too, and every role is tested against it.

## Keeping customers apart

Every new operation is tested with company A trying to read, change or remove something of company B. Every try fails, as if B's records did not exist. Company A cannot even name B's subscription when adding its own account.

## What the review found

A separate reviewer checked the step and tried to break it. It found these, and each was fixed with a test that failed first:

- A customer administrator could mark an address inside the network as "our own server" and use the test button to probe the product's internal services. Now our own servers must be listed in the region file.
- Moving an account to a new address kept its key, so pressing Test would send the key there. Now the move takes the keys away.
- A server of our own was always called without encryption, even when typed with https. Now it is encrypted unless marked otherwise, and never with a key.
- Going back to an earlier key at the same moment the clean-up loop switched it off could leave the account with a switched-off key. Now the restore switches it on again.
- A key with an accented letter, or a very long name, caused a server error. Now each gets a plain message.
- One key the vault could not switch off stopped the clean-up for everyone. Now the others go on, and that one is tried again.

## How we know it works

- 644 Python tests pass, including 33 new ones for accounts and keys, 20 for the connection test and its address rules, and the check that every change leaves exactly one audit entry.
- Website: 136 unit tests, 8 new browser tests at computer and phone sizes, and accessibility checks of the new page, its dialog and its panel, in light and dark.
- The full product journey, on a fresh copy, now ends with the administrator connecting the test model in the website. It shows **Working**, with no change to code.

## Left for later steps

- **A real provider:** the owner tries a real OpenAI key in the website themselves, so the key never passes through anyone else.
- **Moving a copy that is already in use** from the local file to Azure Key Vault needs a tool that is not built yet: the keys that protect authenticator apps would otherwise be lost. A new copy can start with Key Vault at once.
- A **button to go back to an earlier key**.
- The **Models and routes** and **Prices** tabs come with steps 1.15 and 1.16; "Used by" says "No data" until then.

## Where to find it

- Control: `services/control/src/llm_control/providers.py`, `providers_api.py` and `connection.py`
- Address rules: `packages/shared/src/llm_shared/region.py`
- Secret store and Azure Key Vault: `packages/shared/src/llm_shared/secret_store.py`
- The Gateway's five-minute memory: `services/gateway/src/llm_gateway/secrets.py`
- Website: `web/admin/src/pages/models.tsx`
- Database change: `database/migrations/versions/0007_providers.py`
- Tests: `services/control/tests/test_providers.py`, `test_connection.py`, and `web/admin/e2e/providers.spec.ts`
