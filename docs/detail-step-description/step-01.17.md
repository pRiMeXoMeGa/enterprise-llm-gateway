# Step 1.17: Published settings and the Gateway frame

**Finished:** to follow · **Pull requests:** part 1 [#114](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/114), part 2 to follow · **Plan:** [release 1, step 1.17](../build-plan/release-1.md#117-published-settings-and-the-gateway-frame)

This step is large, so it comes in two parts. Part 1 sends the settings to the Gateway. Part 2 builds the frame of the Gateway that will answer calls.

## In one sentence

Every change a company makes is checked, signed and sent to every copy of the Gateway within seconds, and a copy keeps working with the last good settings even if everything else stops.

## Why this step was needed

The Gateway answers the AI calls. It must know each company's models, accounts, projects, teams and prices, but it has no database login, so a stolen Gateway exposes no database. And it must never wait for Control: if Control is down, calls go on. So Control sends each company's settings to the Gateway as one finished package, and the Gateway keeps that package itself.

## What we built (part 1)

**A version for each company.** After every saved change, Control builds the company's settings again. If they are different from the last version, it checks them all together. Then it gives them the next number and signs them. If nothing the Gateway uses has changed, no new version is made.

**Checked before it is sent.** A version that would hold a secret, or that points to something missing, is never sent. An alert is raised instead, once, and the Gateway keeps the last good version.

**Never a secret.** A version holds the address of each provider secret in the vault, never the secret. People who look at a version see only whether an account has a secret.

**Signed, so no one can forge it.** Control signs each version with a key that only Control has. Each Gateway copy has only the public half. It can check a signature, but it cannot make one. What is signed names the company and the number, so no version can be sent to another company or under another number.

**Every copy, within seconds.** Control puts the version in Valkey and tells every copy at once. Each copy also looks for itself every 5 seconds, in case a message was missed. It checks the signature, then switches to the whole new version at once. A call sees the old version or the new one, never a mix.

**Working without anyone else.** Each copy saves the last good version on its own disk. A copy that restarts while Control, the database and Valkey are all stopped still has its settings.

**A suspended company stops.** Its version holds nothing but its status, so its calls stop.

**Which copy uses which.** Each copy reports which version it uses and which it refused. The Worker writes this into the database and raises an alert for a refused version. The Settings page shows each copy with the version it uses, and the latest versions.

**Two copies on one computer.** The one-command start now runs two Gateway copies, as a region does. So a change can be seen to reach both.

## How we know it works

- 22 tests for the signature: changed settings, another number, another company, an unknown key, a forged key name, broken text, and a change of key.
- The Gateway refuses a wrong signature or a broken version and keeps the old one. After a restart it uses the copy on its disk, even with Valkey stopped.
- A change in Control is published within 5 seconds. Nothing is made when nothing changed. A version never holds a secret. A suspended company gets only its status. Broken settings raise one alert.
- Another company can never see a company's versions or its Gateway copies.
- On the real product, started with one command: a project made in the website reaches both Gateway copies within 5 seconds.

## What the review found

A separate reviewer checked part 1 and tried to break it. The signature, the numbering, the disk copy, keeping companies apart and working through a Valkey outage all held up. It found these, and each was fixed with a test:

- **Normal states stopped all publishing.** A company with a budget, a switched-off account that still had connected models, or an archived project that still had teams could not be published any more. The Gateway then kept the old settings, so switching off an account never reached it. Now a version simply leaves out what may not be used, and only real mistakes stop it.
- **An alert that never closed.** The alert "the settings could not be published" now closes once publishing works again.
- **Two copies of Control** could, for a few seconds, put an older version in Valkey. Now Valkey checks and writes the version in one step.
- **One broken report** from a Gateway copy stopped the Worker from writing down the others. Now each report is handled on its own.
- A test of the region check needed the new public key, and a comment on the Settings page was in the wrong place.

Publishing leaves an entry in each company's audit log, as every change must. The tests of the audit log itself switch publishing off, because they check searching and paging with a fixed story.

## Where to find it

- The signature: `packages/shared/src/llm_shared/published_settings.py`
- Building and sending: `services/control/src/llm_control/publisher.py`
- In the Gateway: `services/gateway/src/llm_gateway/published.py`
- Which copy uses which: `services/control/src/llm_control/worker/instances.py`
- The Settings page: `web/admin/src/pages/settings.tsx`
