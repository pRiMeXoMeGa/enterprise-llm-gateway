# Step 1.08: Signing in with your company's Microsoft account

**Finished:** December 30, 2026 · **Pull request:** [#9](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/9) · **Plan:** [release 1, step 1.08](../build-plan/release-1.md#108-microsoft-company-sign-in)

## In one sentence

People can now sign in with the Microsoft account their company already gives them, and their company decides who may come in and what role each person gets.

## Why this step was needed

Most companies already keep a list of their staff in Microsoft, with each person's login. When someone joins, the company adds them there. When someone leaves, the company removes them there.

Without this step, every employee would need yet another password just for this product, and the company would have to remember to remove each person here too. With it, people press **Sign in with Microsoft** and use the login they already have.

There is one danger to avoid. Anyone can create a Microsoft account. So "Microsoft says this is Layla" is not enough: the product must check *which company* Microsoft is speaking for, and that the company said yes.

## What we built

### Signing in with Microsoft

- **The trip to Microsoft and back.** The person presses the button, goes to Microsoft's own sign-in page, signs in there and comes back. The product never sees their Microsoft password.
- **Every answer is checked before anything is believed.** Microsoft sends back a signed message saying who the person is. The product checks:
  - the signature, using Microsoft's published keys;
  - which company sent it, and that the message really comes from that company's part of Microsoft;
  - that it was made for this product and for this very sign-in, and that it has not run out.
  If anything is off, the person is sent back with a short "Microsoft sign-in did not work".
- **Only approved companies.** A company's Microsoft account (a "tenant") must be approved by an organization in the product. An unknown company is turned away.
- **A company is approved by signing in from it.** An administrator presses "approve", goes to Microsoft and signs in with a work account of their company. The product takes the company from Microsoft's checked answer. Nobody types in a company's ID, so nobody can claim another company.
- **The trip is tied to your browser.** A sign-in that leaves from one browser can only come back to that same browser, and only once. Nobody can send you a link that signs you in to *their* account without you noticing.

### Who you are

- **You are known by your company and your Microsoft ID, never by your email address.** Email addresses can be renamed or given to someone new. So two people with the same address in two companies are two separate people, and an account with email and password is never joined to a Microsoft account just because the addresses match.
- **New people are created at their first sign-in,** if their organization allows it. Otherwise, someone signed in with email and password can link Microsoft to their own account first. Microsoft then asks for their password again, to be sure.

### Roles from Microsoft

- A company can link roles in Microsoft (for example *Gateway.Admins*) to roles in this product (for example *Organization admin*).
- **At every sign-in, those roles follow Microsoft.** If Microsoft gives the role, the person gets it. If Microsoft takes it away, the product takes it away too.
- Roles that an administrator gave by hand in this product are marked apart and never touched.
- Only roles for the whole organization can come from Microsoft. The platform owner, roles for one project and temporary roles are always given by a person.

### The second step

- Many companies already ask for a second step in Microsoft, such as a code or a phone prompt. When Microsoft says one was used, the product counts it and does not ask again.
- When Microsoft does not say so, someone with an authenticator app here types a code, as with a password sign-in. An administrator without any second step is asked to add an app first.

### Company email domains

- A company can add its email domain, such as `northwind.example`, and prove it owns it. Several organizations may add the same domain, but only one can prove it. The first to prove it keeps it, and the others' claims are removed, with a note in their own log saying why. So nobody can block a company by adding its domain first. It puts a short text record at its domain provider, and the product looks it up. The text is made from a secret key, so it cannot be guessed or copied from another company.
- Once proved, the company can choose **Microsoft only** for its addresses. Then nobody can sign up or sign in with a password at that domain: they must use Microsoft.
- **Platform owners keep their password,** so the region can always be reached, even on a day Microsoft cannot.

### The settings for each organization

- Approved Microsoft tenants: approve (by signing in from it), change whether new people are created, remove, list.
- Email domains: add, change, prove, remove, list.
- Role links: list, and replace them all at once.
- Reading needs the "organization read" permission. Changing needs "manage sign-in", and a code from the last 10 minutes. Every change is saved in the audit log together with the change itself.

### Microsoft is optional

- **A fresh copy still works without Microsoft.** Until whoever runs a region registers the product in Microsoft and enters two settings, the Microsoft button is off. The website can ask the product whether Microsoft is on, and shows the button only then.
- `CONTRIBUTING.md` explains, step by step, how to connect a real Microsoft tenant.

## Keeping data in its region

Microsoft has one sign-in address for the whole world, `login.microsoftonline.com`, and none inside a region. The rule of this project is: no call to an address outside the region's list.

The owner decided that the UAE region may call that one address, **for sign-in only**. Region files now have a separate list for sign-in addresses. Only "who is this person" travels there: never a question to an AI model, an answer or usage. The EU, India and the US regions have an empty list for now, so the product refuses to start with Microsoft switched on there until the owner approves it.

## How we know it works

- **55 new tests,** 413 in all, every one passing. They use a small **stand-in for Microsoft** that the tests start themselves. It signs real messages with a key of its own, and can be told to send broken ones. No real company or account is needed.
- **Broken messages are refused:** one changed after signing, one signed with another key, one made for another product, one from another issuer, one for another sign-in, one that ran out, and one where a company pretends to be an approved company.
- **To be sure the tests are not empty,** we switched off each check in turn on purpose. Every time, exactly the test for that check failed.
- **Two people, one email address:** two separate accounts.
- **A trip that comes back twice, or to another browser:** refused.
- **Roles:** added from Microsoft, removed when Microsoft takes them away, and a hand-given role kept.
- **Customer A cannot reach customer B:** an administrator of one organization tried all 11 settings operations against another, and every one answered "nothing found", and nothing of the other organization changed.
- **The database rules:** 106 checks, one of them new: the sign-in part of the product can add or remove a role, but never change one.
- **By hand, on a fresh copy:** the new database change is in place, the Microsoft button says "not set up", the settings need sign-in, and no secret appears in the logs.
- **GitHub** now checks that a fresh copy starts with Microsoft sign-in off.

## Choices the owner made

- **Region:** the UAE may call Microsoft's worldwide sign-in address, for sign-in only.
- **Second step:** Microsoft's own second step counts when Microsoft says it was used.
- **Roles:** they follow Microsoft both ways: added and removed.
- **The stand-in for Microsoft** lives in the tests only, so nothing fake can ever sign anyone in on a real server.

## Corrected after an independent review

Before the pull request, a separate reviewer checked the whole step as if someone else had written it, and tried to break it. It found these problems. Each fix has a test that failed before the fix.

- **Any organization could approve another company.** A company's Microsoft ID is not secret, so typing it in proved nothing. Now a company is approved only by signing in from it (see above). The owner chose this.
- **Someone could block a company's domain** by adding it first, without proving it. Now an unproved domain blocks nobody, and the first to prove it wins. The owner chose this too. The database change for it went into the same new database file of this step, because that file was never released.
- **The secret sign-in code from Microsoft was written to the web server's log,** as part of the address. The log now removes it.
- **What a Microsoft sign-in changed was saved in the log without the organization,** so the organization could not see it. Now it is in the organization's own log.
- **A role given by hand that had run out blocked the same role from Microsoft.** Now the old one is cleared first.
- **The sign-in part of the product could delete any role.** The database now lets it delete only roles that came from Microsoft, or ones that ran out.
- **The website could not know whether Microsoft is on.** There is now a question it can ask.
- **Some paths had no test,** such as Microsoft refusing the code, no email address, linking with an unknown company, linking after signing out, and Microsoft changing its signing keys. They have tests now.

## A change of library, and why

The plan named **Authlib** for Microsoft sign-in. While building, we found that Authlib's own part for checking signed messages is marked to be removed, and points to **joserfc**, a library from the same people with the same license. So we use joserfc for the checks, and the one request to Microsoft is made with httpx, which the project already had. To look up the domain records we added **dnspython**, which is free to use (ISC license) and has been kept up for many years.

## Left for later steps

- **1.09** creates organizations through the product. Until then, the tests write them straight into the database. 1.09 should also use the new permission check for every organization operation.
- **1.12** builds the pages: the Microsoft button, the messages for each refusal, the code page after Microsoft, linking Microsoft on your account page, and the settings for domains, tenants and role links.
- **"Confirm it is you"** for someone whose only second step is Microsoft's means signing in with Microsoft again. The page in 1.12 must offer that.
- **People who leave a company** are removed from Microsoft, which stops their Microsoft sign-in at once. Removing their roles here as well needs SCIM, which comes later.

## Where to find it

- The sign-in itself: `services/control/src/llm_control/microsoft.py`, `microsoft_accounts.py` and `microsoft_api.py`
- The settings: `sign_in_settings.py`, `sign_in_settings_api.py`, `domain_proof.py` and `permissions.py`
- The tests: `services/control/tests/test_microsoft.py` and `test_sign_in_settings.py`, and the stand-in in `conftest.py`
- The database change: `database/migrations/versions/0004_microsoft_roles.py`
- How to connect a real tenant: [CONTRIBUTING.md](../../CONTRIBUTING.md#microsoft-company-sign-in)
