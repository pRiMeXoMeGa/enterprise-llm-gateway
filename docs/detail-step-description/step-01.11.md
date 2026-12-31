# Step 1.11: The change log, and proof that nobody changed it

**Finished:** December 31, 2026 · **Pull request:** [#12](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/12) · **Plan:** [release 1, step 1.11](../build-plan/release-1.md#111-audit-log)

## In one sentence

A company's administrators and auditors can now search and download the log of everything that changed, and check that nobody has changed, removed or cut off any of it.

## Why this step was needed

Since the first steps, every change has written an entry into a log, saved together with the change. That log is called the **audit log**. It answers questions like "who gave this person admin rights, and when?" or "who turned on saving prompts?".

Until now, nobody could look at it. A log that nobody can read or check does not prove much. This step makes it useful, and makes it hard to fake.

## What we built

### Searching the log

- **Search by person, action, kind of thing, time, and result.** For example: everything one person did last week, or every try that failed.
- **Changes are shown first.** Reads, such as someone downloading the log, are kept too, but show only when asked for.
- **Newest first,** a page at a time.
- **Download as a spreadsheet file (CSV),** up to 10,000 entries a file. When more were found, the reply says where the next part starts. A cell that a spreadsheet program would run as a formula starts with a `'`, so it is shown as plain text and never run. Each download is itself written into the log.
- **Secrets stay hidden.** Values whose name says they hold a secret, such as a password or a token, show as `[removed]`. They are removed when the entry is written, and again when it is shown, in case an old entry slipped through.

### Refused tries are written down too

- When a member of a company tries something their roles don't allow, the try goes into that company's log, marked as failed. The same try by the same person is written once a minute, so nobody can fill the log with it.
- Someone from **outside** the company leaves nothing in its log. Otherwise, anyone could fill another company's log with junk.
- Sign-ins, failed sign-ins and work the system does on its own were already written down; they stay that way.

### Checking that the log is intact

Each entry carries a **fingerprint** of itself and of the entry before it, like links in a chain. The database refuses to change or delete entries. But someone with full control of the database server could switch that off. So the log is checked in two ways:

1. **The chain.** If an entry was changed, its fingerprint no longer fits. If an entry was removed, there is a gap in the numbers. Either is found at once.
2. **The copies.** Every hour, the background worker copies the newest fingerprint of each company's log to a **separate place**: by default a folder on a disk of its own, away from the database. The worker can write there; the part that answers the website can only read it. The check makes sure every copied fingerprint is still in the log, unchanged.

The copies find the one trick the chain alone can't: **cutting off the end** of the log, even when someone writes new, real-looking entries in its place.

The product works out every fingerprint itself. It doesn't trust the database's own check, because someone in control of the database could rewrite it.

The check answers: is the log intact, where it first goes wrong, how many entries there are, when the last copy was made, whether the copies are late, and whether any line of the copies is damaged.

### Every change leaves exactly one entry

The plan asked for a test that goes through **every action that changes something** and finds an entry for each. It now exists.

It tells one long story in a new, empty copy of the product: first setup, a company, its people, settings, projects, Microsoft sign-in, and the end of each. After every action it counts the new entries.

- Almost every action leaves **exactly one** entry.
- A few leave **two**, and the test says why: confirming an email address that came with an invitation writes once in the region's log (address confirmed) and once in the company's log (joined). Suspending someone also ends their sessions everywhere, which is a second change saved on its own.
- A few leave **none**, also with a reason: they only start a trip to Microsoft, or only check a link. The action that finishes the trip writes the entry.
- **A new action that changes something makes the test fail** until someone adds it to the story.

The story found one real problem: a first sign-in with Microsoft wrote two entries for one change. It now writes one, which says that the account was made at that sign-in.

## What the independent check found

A separate reviewer went through the step as if someone else had built it, and tried to break it. It found ten problems. Each real one got a test that failed first, and then a fix:

- **The check trusted code inside the database.** Someone in control of the database could change an entry and rewrite the database's own check to say all is well. Now the product works out every fingerprint itself, and uses only the database's built-in tools to read the entries.
- **One damaged line in the copies broke the check, and stopped the hourly copy for other companies.** Now a damaged line is skipped and counted, each new copy starts on a line of its own, and a log that can't be copied no longer stops the others.
- **A made-up page cursor with a huge number caused an error** instead of a plain "not valid". Fixed.
- **A large download was built in memory all at once,** up to 100,000 entries. Now a file holds up to 10,000, and the reply says where the next part starts. This also tells the person that there is more.
- **A member could fill the log with refused tries,** by trying the same thing again and again. Now the same refused try by the same person is written once a minute.
- **The check didn't say when the copies had stopped.** It now says when they are late.
- **A first Microsoft sign-in from an invitation wrote that the system had joined,** instead of the person. Fixed.
- **Every new entry read the whole log** to find the one before it, so writing got slower and slower as the log grew. Now it uses the index, and so does the hourly copy.
- **The region's own log is copied but can't be checked yet.** This is left for the step that builds the platform owner's pages.

## Keeping customers apart

- Another company's administrator tried to search, download and check a company's log. Each time they got "not found", and nothing was written into that company's log.
- Each company sees only its own entries. The region's own log is never shown to a company.

## How we know it works

- Tests for searching with every filter, pages, the download, hidden secrets, refused tries, and who may read the log.
- Tests in which the log is tampered with behind the product's back: an entry changed, an entry removed, the end cut off, and the end cut off with a fake entry written in its place. Each is found.
- Each new protection was switched off on purpose, one at a time, and a test failed each time.

## Left for later steps

- **1.12 and after** build the pages to search and check the log.
- **The region's own log:** it is copied every hour already. A check for it comes with the platform owner's pages.
- **How long to keep the log** is still open, as before: it must be decided before the end of the first year of real use.
- The separate place is a folder for now. A copy to cloud storage could be added later as a setting.

## Where to find it

- Searching, downloading and checking: `services/control/src/llm_control/audit_log.py`, and the addresses in `audit_api.py`
- Refused tries: the `Guard` in `operations.py`
- The hourly copy: `services/control/src/llm_control/worker/app.py`, and the database function in `database/migrations/versions/0006_audit_log.py`
- The tests: `services/control/tests/test_audit.py` and `test_every_change.py`
