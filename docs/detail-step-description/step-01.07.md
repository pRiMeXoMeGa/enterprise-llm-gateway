# Step 1.07: A second lock on the door, and the very first administrator

**Finished:** December 30, 2026 · **Pull request:** [#8](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/8) · **Plan:** [release 1, step 1.07](../build-plan/release-1.md#107-second-step-recovery-codes-and-first-setup)

## In one sentence

A password alone is no longer enough for the people who matter most: they now also need a code from an app on their phone. A brand-new copy of the product can get its first administrator safely, without any default password.

## Why this step was needed

Passwords get stolen: from leaks, from fake login pages, from someone looking over a shoulder. If a password is the only thing protecting an administrator, a thief with it can do anything.

A **second step** fixes that. After the password, you also type a 6-digit code from an app on your phone, such as Google Authenticator or Microsoft Authenticator. The code changes every 30 seconds. A thief who has your password but not your phone cannot get in.

There was a second problem. A brand-new copy of the product has no accounts at all. Many products solve this with a default password like "admin/admin", which attackers try first. We never do that.

## What we built

### The authenticator app

- **Adding an app:** you get a setup address, which the website will show as a QR code in step 1.12. You scan it with your phone, and the app starts showing codes.
- **Switching it on:** the app works only after you type its first code. That proves the phone really has it.
- **Ten recovery codes,** such as `k7m2p-x9qrt`, for the day you lose your phone. Each one works once. They are shown only once, so you write them down or print them. They avoid letters that look alike, such as 0 and o, or 1 and l.
- **The secret is locked away.** The phone and the product share a secret. The product keeps it encrypted, with a key from the region's own secret store. Recovery codes are kept only as fingerprints, so nobody can read them back.
- **No new library.** Making the codes follows a public standard and takes about 30 lines with Python's own tools. We checked it against the standard's own examples.

### Signing in with the second step

- After a right password, a person with an app gets no session yet. They get a short waiting ticket, valid for 5 minutes, and are asked for the code.
- **Each code works only once,** even if it is sent twice at the very same moment. A copied code is useless.
- **A little clock difference is fine:** a code also works 30 seconds early or late.
- **Wrong codes** are slowed down and then locked out, exactly like wrong passwords.
- **Shorter passwords:** with a second step, a password may have 8 characters instead of 15, as the US security guidance (NIST) allows.

### "Confirm it is you"

Some actions are dangerous, such as changing a password or naming an emergency account. They now ask for a fresh code if your last one is more than 10 minutes old. So a laptop left open in a café cannot be used for them.

A test checks that every built action marked as dangerous in the API file asks again, and that no other action does.

### Who must have one

- **Who:** platform owners, administrators (organization, security, finance and project admins), and everyone in an organization that asks for it. Every organization asks at the start.
- **Until they add one,** they can only add it, see their own profile and devices, and sign out. Everything else answers "add your second step first".
- **They cannot remove their last one.**
- **Nor can anyone whose password is shorter than 15 characters,** since short passwords are allowed only with a second step. They choose a longer password first.

### The very first administrator

1. Whoever runs the server types one command: `docker compose exec control python -m llm_control.setup_link`. It prints a link.
   - The link works **once**, for **one hour**.
   - The command refuses if the region already has a platform owner.
   - A new link replaces an older one that was never used.
2. The person opens the link and creates their own account: name, email address and password. They become the **platform owner**, the person who runs this region.
3. They add their authenticator app. Until they do, nothing else works.
4. They name an **emergency account**, held by another trusted person, for the day the usual administrators cannot get in.
   - That person gets an email with a link to choose their own password. The link works for 7 days.
   - Then they must add their own second step too.
5. **Every sign-in of an emergency account sends an alert** by email to every platform owner. So nobody can use it quietly.

Setup counts as finished only when all of this is done. Step 1.09, which brings organizations, will refuse to create one before then.

## How we know it works

- **358 Python tests pass** (301 before this step). The new ones prove that:
  - **the same code is refused the second time,** also when it is sent twice at the same moment
  - **an administrator cannot remove their last second step:** a platform owner, an organization admin, a security admin and a finance admin each tried
  - **the setup link fails after use, after an hour, and once a platform owner exists**
  - two people using the same setup link at the same moment create only one owner
  - a recovery code works once, however it is typed (capitals and spaces do not matter)
  - wrong codes are locked out like wrong passwords
  - a dangerous action asks again after 10 minutes
  - someone who must have a second step can only set it up
  - Sara cannot see, switch on or remove Omar's app (both made up)
  - no app secret or recovery code can be found in the database or the logs
- **The codes match the standard's six published examples.**
- **We found and fixed a gap in an older test.** The test comparing the API file with the code had been checking only one address since step 1.05. The software library we use keeps most addresses one level deeper, where the test did not look. It now checks every address, and they all match.
- **Design checks:** 105 database rules (3 new: the admin website cannot read apps, recovery codes or setup links), 34 API and 6 provider checks pass. The API file matches the code.
- **By hand, on a fresh copy through the website:**
  - The empty copy had 0 accounts. The command printed a link, and the link opened.
  - The first owner was created, and the link was refused after that.
  - Naming an emergency account was refused until the app was added.
  - The app came with 10 recovery codes and switched on with its first code.
  - The emergency account's person chose a password from the mail and signed in. The owner got the alert mail.
  - The owner signed in again: the password asked for a code, and the code let them in.
  - A second setup link was refused.
  - No cookie, password, app secret or link appeared in the logs.
- **GitHub** now repeats this on every change: setup link, first owner, held at "add your second step", app switched on with a real code, emergency account named and its mail sent, and a second link refused.

## Corrected after an independent review

Before the pull request, the code-reviewer agent checked this step as if someone else had written it. It found six problems. Each now has a test that failed first, except the fifth, which was only a missing test:

1. **A stranger could take over a new emergency account.** Before its real owner chose a password, someone could sign up with the same email address. A "confirm your email" mail followed, and if the owner clicked it, the stranger's password was set. Now the address of an emergency account counts as confirmed from the start. A sign-up with it only gets "you already have an account", and only the emergency account's own link can set the password. This was the important one: a whole platform owner could have been lost.
2. **A password reset did not stop a sign-in that was waiting for its code.** Now the waiting sign-in remembers when the password was set, and a newer password ends it.
3. **One waiting sign-in could be finished twice** by someone holding two right codes. Now it is taken out while its code is checked, so only one request can finish it.
4. **Choosing a short password and removing the last app at the very same moment** could leave a short password with no second step. Now both wait for each other and check again.
5. **No test showed that one person cannot use another person's codes.** The code was already safe; now a test proves it.
6. **The GitHub check stopped halfway through setup.** It now switches the app on with a real code and names an emergency account too.

## Choices the owner made

- **Someone who must have a second step but has none can only set it up,** rather than working normally for a while.
- **Setup finishes with one emergency account.** The settings page (step 1.12) warns until there are two.
- **The last second step cannot be removed while the password is short.** The product notes whether a password is under 15 characters each time it is set or used, so removing an app needs no password typed again.

## Left for later steps

- **1.08:** decide how a Microsoft sign-in counts as a second step. Otherwise Microsoft users who need one are held at "add your second step".
- **1.09:** refuse platform work, such as creating an organization, until setup is finished.
- **1.12:** the website pages:
  - setup and "choose your password"
  - typing the code after sign-in
  - the QR code
  - the "confirm it is you" box
  - the warning until there are two emergency accounts
- **Later:** a way to make new recovery codes for someone who has used them all.
- **1.14:** cloud secret stores must carry over the key that locks the app secrets.

## Where to find it

- The codes and recovery codes: `services/control/src/llm_control/app_codes.py`
- Apps, checking codes, who must have one: `services/control/src/llm_control/second_steps.py`
- First setup: `services/control/src/llm_control/first_setup.py`, `setup_api.py` and the command `setup_link.py`
- Sign-in with a code: `services/control/src/llm_control/auth_api.py` and `pending_sign_in.py`
- "Confirm it is you" and "set it up first": `services/control/src/llm_control/access.py`
- The database change: `database/migrations/versions/0003_second_step.py`
- The tests: `services/control/tests/test_second_step.py`, `test_first_setup.py` and `test_app_codes.py`
