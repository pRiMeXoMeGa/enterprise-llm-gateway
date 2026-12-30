# Step 1.05: Accounts with an email address and a password

**Finished:** December 30, 2026 · **Pull request:** [#5](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/5) · **Plan:** [release 1, step 1.05](../build-plan/release-1.md#105-accounts-with-email-and-password)

## In one sentence

A person can now create an account, confirm their email address through a link, sign in and sign out, and set a new password if they forget it, all built to resist the usual tricks attackers use.

## Why this step was needed

Everything else in the product depends on knowing who someone is. Sign-in is also the part that attackers attack most, so it has to be careful in ways you cannot see.

The pages for signing in come in step 1.12. Until then, it works through the API, as `CONTRIBUTING.md` shows.

## What we built

### Six actions

1. **Sign up:** give an email address, a name and a password.
2. **Confirm the email address:** click the link in the mail.
3. **Sign in.**
4. **Sign out.**
5. **Forgot password:** ask for a link to set a new one.
6. **Set a new password:** use that link.

A new account **waits**. It belongs to no company and can use nothing, until a company invites the person. That comes in step 1.09.

### Passwords, stored safely

- **We never store the password itself.** We store a scrambled fingerprint made with Argon2id, the method security experts currently recommend. It is slow to compute on purpose, so a thief who steals the fingerprints cannot try billions of guesses quickly.
- **Length matters more than symbols.** A password needs at least 15 characters, or 8 once a second sign-in step exists (step 1.07). We never force symbols like `!#$`, and passwords never expire, because both push people towards weak, predictable passwords.
- **Passwords are refused when they are:**
  - on a list of 46,483 passwords known from data leaks, taken from the UK National Cyber Security Centre's list of the 100,000 most used passwords. The list is kept inside the product, so no outside service is asked.
  - mostly made of the person's own email address or name, or the product's name
  - nearly all the same character, such as `aaaaaaaaaaaaaaa`
- The same password typed on a different keyboard still matches.

### One-time links

- A confirmation link works for 24 hours, and a new-password link for 30 minutes.
- **Each link works only once.** A new link switches off the older ones.
- Only a fingerprint of the link is stored, so even someone who reads the database cannot use it.
- The secret part of the link sits after a `#` sign. That part is never sent to the server, so it never shows up in server logs.
- Setting a new password signs the person out everywhere else, in case someone else was signed in.

### Giving nothing away

An attacker often tries to learn whether an email address has an account, for example to target that person. So:

- Sign-up and "forgot password" **always give the same answer**, whether or not the account exists.
- A wrong password and an unknown address get **exactly the same error**.
- **Even the timing is the same.** For an unknown address, the product still does a full password check, sends any mail after the answer, and never answers in under half a second. A stopwatch tells an attacker nothing.
- Signing up again with an address that is not yet confirmed sends a new link. Each link carries the password of its own sign-up, and the link that confirms the address decides the password. (Before the review below, the first password stayed, which was a mistake.)

### Slowing down guessers

The memory store counts wrong tries:

- From the 3rd wrong try within 15 minutes, each answer waits one second longer, up to 5 seconds.
- The 10th wrong try locks the account for 15 minutes.
- 50 wrong tries from one IP address lock that address.
- Unknown addresses are counted the same way, so locking gives nothing away either.
- Mails to one address, and requests from one IP address, are limited too.
- "Forgot password" still works while an account is locked.

All these numbers are settings, with safe start values.

### A first sign-in session

- Signing in creates a session and a small signed note in the browser, called a cookie, that lasts 10 minutes.
- The cookie is protected: page scripts cannot read it, it travels only over secure connections, and other websites cannot use it.
- It is signed with a random key that the product makes on its first start.
- Renewing the session comes in step 1.06.

### Emails

- The mail texts live in a language file, one file per language.
- They never include the person's name. Anyone can sign up with someone else's address and type any "name", so a name could be used to send a convincing fake message.

### The caller's real address

The website server passes on the caller's real IP address, and replaces anything the caller claims. Control believes it only when a setting says it sits behind that server.

## How we know it works

- **235 Python tests pass.** New ones prove that:
  - **the whole journey works:** sign up, read the mail in the local mailbox, confirm, sign in and sign out. The new account belongs to no company, and the change log shows each step.
  - a link used twice, too late, of the wrong kind, or replaced by a newer one is refused
  - Sara's new-password link changes only Sara's password (Sara is made up)
  - **known and unknown addresses get the same answer, and the same timing within 50 thousandths of a second** over many tries
  - wrong tries slow down and then lock, one IP address can be locked while another still works, and a reset works while locked
  - **no password or link** appears in the database, the change log or the logs
  - the sign-in login cannot read any company's data
- **By hand, with a fresh copy:**
  - Sign-up answered in about half a second, and the mail arrived.
  - Signing in before confirming was refused.
  - Confirm, sign-in and sign-out worked.
  - A wrong password and an unknown address got the same answer, in the same time.
  - The change log recorded the caller's real address.
- **GitHub** repeats the whole journey on every change.

## Choices the owner made

- **The leaked-password list:** the NCSC's list, kept to passwords of 8 characters or more and stored compressed inside the product. A bigger list of one's own can be added with a setting.
- **The slow-down and lock numbers** above were accepted as start values.
- **Pages:** they wait for step 1.12. This step proves the journey through the API.

## Things worth knowing

- **Mail is sent right after the answer.** If Control stops in that moment, the mail is lost and the person asks again. A later step may send mail through a queue.
- **Someone else can lock your account** by typing wrong passwords for your address. The lock is short, and "forgot password" still works.

## Left for later steps

- **1.06:** renewing sessions, the 12-hour and 30-day limits, and a list of devices
- **1.07:** the second sign-in step, which also allows 8-character passwords
- **1.09:** joining the company that invited you
- **1.12:** the pages that the mail links open
- **Bot protection and new-device alerts:** no step has them yet

## Corrected after an independent review

On December 30, 2026, a separate check of steps 1.01 to 1.05 tried to break this step, and found three real gaps. All three are fixed, each with a test that failed before the fix:

1. **Someone could choose your password before you signed up.** An attacker signs up first with your email address and their own password. They can't confirm it, because the mail goes to you. But when you later signed up and clicked the link, the account opened with **their** password. Now each confirmation link carries the password of the sign-up that sent it. The link you click decides the password, and all the other links stop working.
2. **Guesses sent at the very same moment got past the lock.** The lock was checked first, and the guesses were counted only afterwards. Ten guesses sent together all got through, even with a lock after three. Now each guess is counted **before** its password is checked, so the fourth one is refused, however fast they come.
3. **Many guesses at once showed whether an account exists.** For a real account, the guesses queued up one behind the other, because each one held the account's row while the slow password check ran. For an unknown address they ran side by side, so a real account answered more slowly. Now the password check holds nothing, and every wrong guess writes exactly the same note in the change log, with or without an account.

Two smaller ones:

- **Erased accounts:** signing in to an erased account crashed with a server error, which differs from the answer for an unknown address. It now gets the same answer. Nothing can erase an account yet, so nobody could have hit this.
- **Your own leaked-password list:** a setting pointing at a missing file used to crash Control at start. Now the start stops with a plain message, and `CONTRIBUTING.md` shows how to hand the file over.

## Where to find it

- The account actions: `services/control/src/llm_control/accounts.py` and `auth_api.py`
- Password rules: `services/control/src/llm_control/passwords.py`
- Slowing down and locking: `services/control/src/llm_control/throttle.py`
- The leaked-password list and its license: `services/control/src/llm_control/data/`
- Mail texts: `services/control/src/llm_control/mail_texts/en.toml`
