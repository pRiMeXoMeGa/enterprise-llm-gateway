# Step 1.13: Pages for people, projects and settings

**Finished:** December 31, 2026 · **Pull request:** [#16](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/16) · **Plan:** [release 1, step 1.13](../build-plan/release-1.md#113-pages-for-people-projects-and-settings)

## In one sentence

A company can now be set up completely in the website: the platform owner creates it, its first administrator joins from an email, and then invites people, gives them roles, makes projects and teams, sets the company's settings, and checks every change in the audit log, without anyone touching the server.

## Why this step was needed

Steps 1.09 to 1.11 built everything behind the scenes: companies, people, roles, invitations, projects, teams and the audit log. But using them meant sending requests to the server by hand. Step 1.12 built the website's frame and the sign-in pages.

This step adds the pages that an administrator uses every day.

## What we built

### People

- **A list of everyone** in the company, with their role, the projects they work in, and when they were last active. You can search by name or address, and show only people who are waiting, active or suspended.
- **Click a person** to see their details beside the list. An administrator can:
  - change their role. Each role is explained where you choose it, such as "Analyst: sees numbers, never prompts or replies". Project roles also ask for the project.
  - let them read saved prompts. This needs an end date, at most 30 days away, and a reason that goes into the audit log.
  - approve someone who is waiting, suspend or restore someone, sign them out on every device, or remove them from the company. Before removing, the page says what happens: their roles end and their keys stop, but their own account stays.
- **Nobody can change themselves** here. An administrator does not see those buttons on their own row.
- **When a role changes,** the new role is given first and the old one taken away after. So a company is never left without an administrator, not even for a moment.

### Invite people

Type one or more email addresses, choose the role, and for a project role choose the project and, if you like, a team. Each invitation works only for its own address, for 7 days. Invitations not used yet show below the list, and an administrator can withdraw them.

### Projects and teams

- **Projects,** each with its teams below it. Requests, cost and success rate say "No data" for now: they fill in once the gateway is used (step 1.28). Budgets say "No budget set" until budgets come (step 1.26).
- **New project:** a name and an owner. Saving prompts is off at the start, and the form says so.
- **New team:** a name, the project, a team lead, and other members, chosen from the company's people.
- **The project page** has the project's name, owner, whether prompts and replies are saved (not at all, only failed requests, or all), how many days they are kept, and the longest answer allowed.
- **The team page** shows who is in the team and who leads it. People can be added, made lead, or taken out, and the team can be removed. Its old usage stays with it.

### Audit log

Every change, newest first: when, who, and what they did, in plain words such as "Gave a role". You can choose the time (today, last 7 days, last 30 days or all), the person, and whether to show only changes, only refused tries, or everything. Click an entry to see each value before and after, the reason, and the address it came from.

**Check the log** proves that no entry was changed or deleted. **Export** downloads the entries as a spreadsheet file.

### Settings

- The company's **name** and **language**.
- The **region**, shown but not changeable: another region is a separate copy with its own accounts.
- **Ways to sign in:** email and password on or off, and whether everyone needs a second step.
- **Company sign-in** from step 1.08: company domains (with the record to publish, and a "Check now" button), Microsoft tenants, and which Microsoft roles give which roles here.
- **Emergency accounts,** for platform owners only, with a warning until there are two.
- **What we keep:** usage records for 24 months, the audit log forever, and prompts only when a project turns it on.

### Organizations, for platform owners

A list of every company in the region with its people, requests, cost, how much of its budget is used, and its state. A form beside it creates a new company with its first administrator's address and an optional monthly budget. A company can be **suspended**, and now also **brought back**, each time with a reason.

### Your roles on your account page

The account page now shows your role in each company you belong to.

## Two questions the owner answered

1. **What may a project admin see of the company's people?** Only the names and email addresses of active people, so they can choose team members. No roles, no projects, no activity. The full People page stays for roles over the whole company.
2. **Can a suspended company come back?** Yes. A platform owner can bring it back, with a reason and a fresh code from their app. Its people get back the access they had.

## When two people change the same thing

Say two administrators open the settings at the same time. One changes the name and saves. A moment later, the other changes the language and saves.

The second save is refused, so nothing is overwritten. The page then shows what the first person changed, for example "Name: ~~Northwind Traders~~ → Northwind Trading", with two buttons: **Save my change again**, or **Keep their version**. A second try sends only what this person changed, so the first person's change stays too.

This works on the settings, the project page and a person's state.

## Each role sees only what it may use

- The menu shows only pages the person may open. A project admin sees Projects, but not People, Audit log or Settings: those need a role for the whole company. (While building this, we found that a project admin's menu showed People, which the server would then refuse. That is fixed.)
- Buttons follow the same rule: only administrators see "Invite a person" and "New project". A project admin sees "New team" for their own project, and can change only their own project.
- If someone opens a page they may not use, the page says so, in words.
- The server refuses everything else anyway: the tests from steps 1.09 and 1.10 already try every operation with the wrong role.

## What the independent check found

The code-reviewer agent read everything this step changed, as if someone else had written it. It found four important problems and five small ones. Each was fixed, with a test that failed before the fix:

1. **The role form could delete roles.** Someone with two roles, such as Developer and Analyst, lost the second one when an administrator pressed Save, even without changing anything. Now the form changes only the role it shows, Save stays off until something changes, and each extra role has its own "Take away" button.
2. **A refused change looked done.** When suspending someone was refused, or the person closed the "confirm it is you" box, the panel still said "Suspended". Now it changes only once the server agrees.
3. **People who only read saw broken pages.** On the project and team pages, developers and analysts saw no owner and "Someone not active" for every team member. Each visit also left a refused try in the audit log. Now the website does not ask for names it may not see, and says "Shown to administrators".
4. **Money with tiny amounts broke a page.** The database can write zero as `0E-10`, which the website refused to read. The server now always sends plain numbers like `0.0000000000`.
5. Smaller ones: a role change that failed halfway now shows the roles the person really has; the People list updates after a suspend; a failed try to add people to a new team no longer makes the team twice; the latest end date for reading prompts follows your own clock; the Organizations page shows more than 200 companies; and an audit entry with no text yet says "Made a change".

Two points are left for the owner to decide:

- **Team members and Microsoft role links** are sent as a whole list. The website now reads the list again just before saving, so another person's change is kept, unless both save in the same fraction of a second. Closing that gap fully needs a change to the API.
- **Should developers see their team members' names?** Today only project admins and company-wide roles see names.

## Keeping customers apart

The new list of names has a test in which customer B's administrator and project admin try to read customer A's names, and get "nothing here". The test that tries every company operation as another customer now includes it too. Bringing back a company and the list of emergency accounts are for platform owners only. Everyone else gets "nothing here", so nobody learns that those pages exist.

## Money stays exact

"Budget used" is money spent divided by the budget, as the formula file says. The website works it out with whole numbers, never with floating point, so 562.00 of 1,000.00 is always 56.2%. A test checks it, also for rounding.

## How we know it works

- **Server tests:** role names in `/me`, the list of names (for project admins, never for developers or other customers, nor after a role runs out), the emergency accounts, and bringing a company back (only when suspended, with a reason, with a fresh code, and an audit entry). A mutation check: removing the one line that lets project admins use the list of names makes the test fail.
- **Website unit tests:** what changed meanwhile, what a change sends, the budget formula, the roles a person may give, and the menu rule.
- **Browser tests,** on a computer screen and a phone screen (216 in all): inviting people, changing a role and finding it in the audit log, approving someone, the right to read prompts, creating a project and a team, adding a person to a team, both ways of handling a change made meanwhile, the settings, the platform owner's page, and for five roles which menu items and buttons they see.
- **Accessibility:** every new page is checked against WCAG 2.2 AA, in light and dark.
- **The whole product,** started with one command, goes from an empty copy to a company with an administrator, a project, a team, an invited person whose role was changed, and that change in the audit log, all through the website.

## Left for later steps

- Requests, cost, success rate and charts fill in with usage (step 1.28). Budgets come in step 1.26, routes in 1.24, limits for each minute and the emergency stop in 1.25. Their parts of these forms come with them.
- New companies cannot choose models yet: the model catalog comes in step 1.15.
- The Organizations page cannot yet show "Invited" for a company whose first administrator has not joined.
- Checking the region's own audit log (noted in step 1.11) is still open.
- The yearly access check and the backups tab come in steps 1.27 and 1.33.

## Where to find it

- Pages: `web/admin/src/pages/` (`people.tsx`, `projects.tsx`, `project.tsx`, `team.tsx`, `audit.tsx`, `settings.tsx`, `organizations.tsx`)
- The "changed meanwhile" part: `web/admin/src/components/versioned.tsx` and `web/admin/src/lib/changes.ts`
- The budget formula: `web/admin/src/lib/money.ts`
- The new server operations: `services/control/src/llm_control/organizations_api.py`
- Tests: `services/control/tests/test_people_pages.py`, `web/admin/e2e/people-projects.spec.ts`, `web/admin/e2e-product/first-setup.spec.ts`
