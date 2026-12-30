# Step 1.06: Staying signed in safely, and seeing your devices

**Finished:** December 30, 2026 · **Pull request:** [#7](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/7) · **Plan:** [release 1, step 1.06](../build-plan/release-1.md#106-sessions-renewal-and-devices)

## In one sentence

Once signed in, a person now stays signed in safely while they work, can see every device they are signed in on, and can sign any of them out, and a stolen sign-in is caught and stopped.

## Why this step was needed

Step 1.05 let a person sign in, but the sign-in lasted only 10 minutes and could not be renewed. Nobody can work like that.

Simply making it last for days would be dangerous. If someone copied it, for example from a shared computer or with harmful software, they could use it for days too. So this step uses the method security experts recommend: short access that is renewed again and again, with renewal tickets that work only once.

Think of a cinema that gives you a new wristband every 10 minutes. Each time, you hand back your old wristband to get a new one. If someone copied your wristband and tries to hand it in later, the cinema sees that this band was already handed back. It knows something is wrong and cancels both.

## What we built

### Two cookies, and nothing else in the browser

A cookie is a small note that the website keeps in your browser.

- **The access cookie** lets you in for 10 minutes.
- **The renewal cookie** gets you a new access cookie when those 10 minutes run out.

Both are protected:

- Scripts on the page cannot read them, so harmful code on a page cannot steal them.
- They travel only over secure connections.
- The renewal cookie goes to **one address only**, the renewal address, and never along with other requests.
- No other website can make your browser send it.

Nothing else is kept in the browser's storage, where scripts could read it.

### Renewal tickets that work once

- Each renewal gives a new renewal ticket and switches off the old one.
- **Two tabs at once:** if you have two tabs open and both renew at the same moment, the second one is told "this was just renewed" and changes nothing. Both tabs share the same new cookies, so you stay signed in in both.
- **A copied ticket:** if an old ticket comes back more than 10 seconds later, it was copied. The whole session is ended at once, for the thief and for you, and this is written in the change log. You simply sign in again.
- Only a fingerprint of each ticket is stored, never the ticket itself.

### Time limits

- **12 hours without use** ends a session. So does **30 days after sign-in**, however much it is used.
- Both are settings (`SESSION_IDLE_HOURS` and `SESSION_MAX_DAYS`), with these safe start values.

### Signed out means signed out, at once

Every request checks that its session is still open. When you sign out a device, it is refused **right away**, not only when its 10 minutes run out.

### Changes only from the product's own website

A harmful website could try to make your browser send a change to our product, using your cookies, without you knowing. Browsers always say which website a change comes from. So now every change must come from the product's own website address, or it is refused.

This also covers signing up and signing in, so nobody can secretly sign you in to an account of theirs.

Hand-written tools such as `curl` must name the address themselves. `CONTRIBUTING.md` shows how.

### My account

- **See my profile:** name, email address, language, time zone, and the companies I belong to, with what I am allowed to do in each. A new account belongs to no company yet, so that list is empty until step 1.09.
- **Change my name, language, time zone,** and whether release notes come by email. A time zone must be a real one, such as "Asia/Dubai". A language must be one the product has words for.
- **Change my password:**
  - You need the current password.
  - Wrong guesses are slowed down and locked out, exactly like at sign-in.
  - The new password follows the same rules as at sign-up.
  - Every **other** device is signed out, and this one stays signed in.

### My devices

- **A list** of every device that is signed in. Each has a short name made from the browser's own description, such as "Firefox · Windows" or "Safari · iPhone", plus its IP address, when it was last used, and which one is **this** device.
- **Sign out one device**, for example a phone you lost.
- **Sign out all devices,** this one too, so you can start clean everywhere after a fright.
- Another person's device simply "does not exist" for you. Trying to end it gets the same answer as a made-up one.

### Everything is written down

Signing in, each renewal, signing out, changes to your profile and password changes each leave an entry in the change log. That is about 6 renewals an hour for each person who is working.

## How we know it works

- **301 Python tests pass** (251 before this step). The new ones prove that:
  - **a stolen renewal ticket ends the session**, also for the real owner
  - **two tabs renewing at the same moment both stay signed in**
  - **a password change ends all other sessions**, and keeps this one
  - **"done when":** you sign in on a laptop and a phone. The laptop sees the phone in the list, ends it, and the phone is refused at once.
  - the 12-hour and 30-day limits end a session, and both are settings
  - changes without the website's address, or from another address, are refused
  - Sara cannot see or end Omar's devices (both made up)
  - no ticket or cookie appears in the database, the change log or the logs
  - device names come out right for Chrome, Edge, Firefox and Safari on Windows, macOS, Linux, Android, iPhone and iPad
- **Design checks:** 102 database, 34 API and 6 provider checks pass, and the API file matches the code.
- **By hand, with a fresh copy through the website:**
  - A change without the website's address was refused.
  - Sign-up, confirm, then sign-in on a "laptop" and a "phone" both worked.
  - Renewal worked.
  - The list showed "Firefox · Windows" (this device) and "Chrome · Android".
  - The laptop ended the phone, and the phone was refused at once, also for renewal.
  - The logs held no cookie or password.
- **GitHub** now repeats this journey on every change: sign up, confirm, sign in, renew, list devices, sign out everywhere.

## Corrected after an independent review

Before the pull request was merged, the code-reviewer agent checked this step as if someone else had written it. It found four problems, and each now has a test that failed first:

1. **Two tabs renewing at the same moment sometimes got a server error** instead of "just renewed", in about 1 try in 7. The second renewal waited for the first, then still saw the old ticket as unused. Now it waits for the ticket too, so it sees that the ticket was just used.
2. **A weak new password counted as a wrong guess,** although the current password was right. After enough tries, the person was locked out of signing in. Now only a wrong current password counts.
3. **Wrong current passwords were not slowed down,** although this page said they were. Now they wait exactly as wrong sign-ins do.
4. **A wrong current password was written in the change log as an ordinary failed sign-in,** with no person or device. Now the entry says "wrong current password", and names the person and the session that tried it.

## Choices the owner made

- **A signed-out device is refused at once,** not after up to 10 minutes. This costs one small database check per request.
- **Every renewal is written in the change log,** like every other change. The rule stays exactly as written.
- **"Sign out all devices" includes this device.**
- **Changes without a website address are refused.** It is the safest choice, and tools like curl add one line.

## Left for later steps

- **1.07:** asking for the second sign-in step again before a password change, when the last check is more than 10 minutes old
- **1.09:** joining companies, which fills the list of companies and permissions
- **1.12:** the website renews by itself, only while the person is active. Otherwise a tab left open would never reach the 12-hour limit.
- **1.36:** load tests should measure the change log, because every renewal now waits its turn there

## Where to find it

- Sessions and renewal: `services/control/src/llm_control/sessions.py`
- The two cookies: `services/control/src/llm_control/session_cookie.py`
- The check on every request: `services/control/src/llm_control/access.py`
- Changes only from the website: `services/control/src/llm_control/origin.py`
- My account routes: `services/control/src/llm_control/me_api.py` and `my_account.py`
- Device names: `services/control/src/llm_control/devices.py`
- The tests: `services/control/tests/test_sessions.py`
