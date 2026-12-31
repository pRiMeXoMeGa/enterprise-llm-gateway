# Step 1.12: The website, signing in, and your own account

**Finished:** December 31, 2026 · **Pull requests:** [#13](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/13), then [#14](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/14) and [#15](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/15) for the QR code · **Plan:** [release 1, step 1.12](../build-plan/release-1.md#112-website-foundation-sign-in-and-own-account)

## In one sentence

The product now has a real website: people can sign up, sign in, protect their account with an app on their phone, reset a forgotten password, and set up a brand-new copy of the product without typing a single command after the first one.

## Why this step was needed

Until now, everything worked, but only for someone who could send requests to the server by hand. The website was just a start page.

This step builds the website's foundation: the frame every page sits in, the parts every page reuses, and the pages for getting in. Later steps add the pages for people, projects, models and reports on top of it.

## What we built

### The frame around every page

- **A menu that depends on your role.** An analyst sees the usage pages. An administrator also sees people, projects, keys, the audit log and settings. Nobody sees a menu item they could not use.
- **An organization switch,** for people who belong to more than one company, and a region section for the platform owners who run the whole copy.
- **Find a page with Ctrl+K.** Type part of a page's name and press Enter. It lists only pages you may open. On a phone, the same search opens from a button.
- **Notifications,** which say "No notifications yet." for now. Later steps fill them.
- **Your account menu:** your account page, light or dark look (or "like this device"), and sign out.
- **The trial notice.** While this copy still uses the built-in stand-ins, such as the local mailbox, administrators see a notice on every page, so nobody forgets to replace them before real use. Other people don't see it, and the server refuses to tell them.
- **On a phone,** the menu opens from a button at the top, tables turn into cards, and every button is big enough for a finger.

### Getting in

- **Sign up.** The answer is always "check your email", whether the address is new or not. That way nobody can use the form to find out who has an account.
- **Confirm your address** from the link in the email.
- **Sign in** with email and password, or with Microsoft when a company has set that up.
- **The second step:** the six-digit code from an app on your phone, or one of your recovery codes.
- **Forgot password:** a link by email, valid for 30 minutes.
- **Invitations:** the link in an invitation email signs you in or up, and then you join the company.
- **Waiting:** someone with an account but no company yet sees a page that explains what to do.
- **After sign-in you go back to the page you wanted,** but only to a page of this website. A link that tries to send you elsewhere after sign-in takes you to the start page instead.

### The very first setup

A new copy of the product has no accounts and no default password. The person setting it up runs one command, which prints a link that works once, for one hour. Everything after that happens in the website:

1. **Your account.** You become the first platform owner.
2. **Second step.** Scan the QR code with an authenticator app on your phone (or type the key shown below it), type the code, and keep the ten recovery codes (copy or print them).
3. **Emergency account.** Invite a second platform owner, kept by another person, for the day your own account doesn't work.

Until the third step is done, the start page reminds the platform owner to finish it.

### Your own account

- Change your name and language.
- Link Microsoft, and change your password.
- Add or remove authenticator apps.
- See every device that is signed in, see which one is this device, sign out one device, or sign out everywhere.
- Changes that matter, such as adding an app, first ask for a fresh code: **"confirm it is you"**. Someone who signs in with Microsoft can confirm with Microsoft instead.

### Staying signed in, safely

A sign-in lasts 10 minutes at a time. The website quietly renews it while you are using the page. A tab that nobody touches is not renewed, so a forgotten tab on a shared computer signs itself out.

### Languages and direction

- **Every word on every page comes from the language file.** None is written into the page code. A test stops the build if one is.
- **Pages turn around for right-to-left languages,** such as Arabic. Layouts say "start" and "end", never "left" and "right"; a test checks that too.
- Arabic is not translated yet. A **made-up test language** shows every page from right to left today: open any page with `?lang=ar-XB`.

### The look

The colors and fonts follow the [pictures](../screens.md#look), in light and dark. The fonts are served by the product itself, so no page ever calls an outside font service. The ready-made parts (buttons, menus, dialogs, tables) come from shadcn/ui on Base UI, which are open source and ours to change.

### A wrong field name stops the build

The website's knowledge of the server's answers is made automatically from the server's API file. If the website asks for a field that doesn't exist, the build fails, instead of a page failing in front of a person. The automatic checks also make sure this knowledge is up to date.

## What the independent check found

A separate reviewer went through the step as if someone else had built it, and tried to break it. It found seven problems and four small points. Each real one got a test that failed first, and then a fix:

- **The automatic style check failed,** so the checks on GitHub would have gone red. Two lines of new code tripped it. Fixed.
- **Adding a second app, and linking Microsoft, never asked "confirm it is you".** The server asks for a fresh code, but the page only showed an error with a "Try again" button that could never work. Both now ask for the code, then carry on.
- **After 10 minutes without renewing, a change just failed.** Saving your name showed "Sign in first" again and again, and the setup pages never renewed at all. Now any refused request renews the sign-in and is sent once more. If that's no longer possible, you go to the sign-in page and come back afterwards. The pages outside the frame renew too.
- **The check for words written into page code had holes.** It missed words chosen with "this or that", words joined together, and some attributes that screen readers read out. Some ways of writing "left" also slipped through. It catches all of these now. None had made it into the pages.
- **The email confirmation page, opened without its link, never said anything was wrong.** It does now, like the other link pages.
- **The website's own safety rules blocked some of its fonts.** The build had put small font files inside the page code, which the safety rules don't allow. A second, harmless block came from a library testing what it may do. Both fixed. The full run now fails if the safety rules block anything.
- **The step's notes were not written yet** when the review ran. They are now.
- Small points, also fixed: one question was asked on every page load for people who don't need its answer; three ways of losing the administrator role had no test; the account page ignored the company you chose last; and links back after sign-in now refuse invisible characters, as the server already did.

## Added after the step: a QR code to scan

At first, the page to add an authenticator app showed only the key, as the design picture did. Typing a 16-letter key on a phone is slow and easy to get wrong. So after the step, the owner asked for a QR code: the square pattern a phone camera reads.

- **Where it shows:** in all three places that add an app: the first setup, "Protect your account", and "Add an app" on your account page.
- **The key and the link stay,** below the code, for anyone who can't scan.
- **Black on white, always,** also in the dark look, with the empty border the QR standard asks for, so every phone camera reads it.
- **The key never leaves the browser.** A small library, `uqr`, works out which squares are black. The page draws them itself, so nothing is sent to another service to make the picture. The library uses the MIT license and needs no other packages.
- **Tested:** a test checks that the drawing matches the library's squares exactly, and a browser test checks that all three places show the code, on computer and phone sizes. The accessibility check covers these pages too.

**The design files were updated to match.** The second step of the first-setup drawing (`design/FirstSetup.dc.html`) now shows the QR code, the label above the key, and the "open in an authenticator app" link. The phone drawing uses the same file, so it changed too. The picture in Screens (`diagrams/screens/first-setup-code.png`) was made again from the drawing, at the same size as before.

## Keeping customers apart

- The list of stand-ins in use is now only for administrators: platform owners, and people who manage an active company. Someone from another company, a suspended company, a suspended member, a role that ran out, or a role for one project only: each is refused. Each case has a test.
- The website only shows what the server sends for the signed-in person. Hiding a menu item is for comfort only: the server refuses the action anyway.

## How we know it works

- **Browser tests** on computer and phone sizes for sign-up, address confirmation, sign-in, the second step, password reset, invitations, the first setup, the menu by role, the trial notice, search, devices, renewing, and the right-to-left language. They run against a stand-in for the server, so they need nothing else running.
- **An accessibility check of every page** (WCAG 2.2, level AA), in light and dark, on computer and phone, and in the right-to-left language. On the first run it found that two buttons said something different from what they showed. Fixed.
- **The full run:** the automatic checks on GitHub start the whole product from an empty copy, and a browser goes all the way from the setup link to a signed-in platform owner. It adds the app, invites the emergency account (the email arrives in the local mailbox), signs out and signs in again. This is the step's "done when", and it passes.
- Each new protection on the server was switched off on purpose, one at a time, and a test failed each time.

## Left for later steps

- **Pages that later steps build** already show in the menu, by role, and open a short "comes in a later step" page.
- **Settings (step 1.13):** the warning until there are two emergency accounts, and the Microsoft domain, tenant and role link settings.
- **Role names** on the account page: the server doesn't send them yet. Step 1.13 can add them with the People page.
- **The reason a password was refused** is shown as one general text. The server's reason is in English only; it should send a code the language file can name.

## Where to find it

- The website: `web/admin/src`. Pages are in `pages/`, shared parts in `components/`, the addresses in `router.tsx`, and every word in `locales/en.json`.
- The QR code: `web/admin/src/components/qr-code.tsx`, used by `add-app.tsx`
- Talking to the server, and renewing the sign-in: `web/admin/src/api/client.ts` and `session.ts`
- The rules for page code: `web/admin/src/rules.test.ts`
- Browser tests: `web/admin/e2e` (with the stand-in server) and `web/admin/e2e-product` (the whole product)
- What the server adds for the website: `services/control/src/llm_control/my_account.py`, `me_api.py` and `app.py`, with tests in `services/control/tests/test_website_api.py`
