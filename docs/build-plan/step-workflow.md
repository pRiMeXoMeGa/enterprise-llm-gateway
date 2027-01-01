# How a step is built, from start to finish

The full way Claude Code works through one step of the [build plan](README.md). The short version is in the README, under "For Claude Code: how to do a step". When the two disagree, the README and the [rules in CLAUDE.md](../../CLAUDE.md) win; tell the owner and correct this file.

## Before the code

1. **Read.** Read the step in the release plan, the notes that earlier steps left for it in [Progress](progress.md), the [decisions](../decisions.md), the pictures in `diagrams/screens/` and the code the step touches.
2. **Ask only what the documents do not answer.** This means choices that are hard to change later, new libraries or services, anything that costs money, and any move away from a decision. Small choices that are easy to change are made, then named in the pull request.
3. **Show a short plan.** It lists the files, the tests and the open questions. Then make a branch from `dev`, named after the step, such as `step-1.15-model-catalog`.
4. **Save time, without skipping a check.**
   - Remind the owner to keep the computer awake while the step runs. A sleeping computer stops the review.
   - Split a step marked Large into two pull requests, for example the server first and the pages second. The second review gets the whole step plan and the first part's changes.

## Building

5. **Tests first.** Write the test for each rule of the step, run it, and see it fail. Only then write the code that makes it pass.
6. **Test every rule that never bends.** This covers:
   - one customer trying to reach another's data, and failing, for every operation;
   - nothing leaving the region;
   - exact money, never floating point;
   - one audit entry with every change;
   - each role seeing only what it may;
   - no secret or prompt anywhere.
7. **Change the database only through a new migration,** never by editing a released one. Make the same change in `database/schema.sql`, then rebuild the API file and the website's API types.
8. **Pages.**
   - All text comes from the language files, and the layout uses start and end, never left and right.
   - Compare each page with its picture.
   - Each page gets browser tests at phone and computer size, and accessibility checks in light, dark and right to left.

## Checking

9. **Run every check:**
   - Python format, lint and types;
   - the full Python tests;
   - the design checks;
   - the website check, build, unit tests and browser tests;
   - gitleaks on what is staged.

   The commands are in [CLAUDE.md](../../CLAUDE.md) and [CONTRIBUTING](../../CONTRIBUTING.md).
10. **Use the product the way a person would.** Start a fresh, throwaway copy with Docker under its own project name, such as `llm-check`, and walk through it in a browser from an empty copy to the step's "Done when". Then remove it with its data.
    - Never delete or reset the owner's own copy.
    - During long runs, pause it (`stop`) and start it again afterwards, with its data kept.
11. **When a check fails, find the cause and fix it.** Never switch off, skip or weaken a test, check or security rule to get a green result. Say what fails instead.

## Writing it down

12. **Update the documents.** Change every document the step made untrue, and add the step's choices to [Decisions](../decisions.md).
13. **Tick the step in [Progress](progress.md),** with notes for later steps: what was left out and why.
14. **Write the plain-words description.** Name it after the step, such as `docs/detail-step-description/step-01.15.md`. It says, in everyday words:
    - what was built and why;
    - the owner's choices;
    - what the review found;
    - how it was checked;
    - what is left for later.

    Add it to that folder's README.

## Review

15. **Commit, and start the code-reviewer agent** against `dev`. It reads the branch as if someone else had written it, tries to break it, and changes nothing.
    - Start it as soon as the code is written, while the long checks run.
    - Give it the results of the checks already run, so it spends its time on the code, not on running them again.
16. **Check each finding yourself.** Fix every real one with a test that fails first. If a finding is wrong, or belongs to a later step, say why. Anything changed after the review started goes back to the reviewer.
17. **Run all checks again.** Walk through the product again when the fixes touch what the walk-through uses.

## Pull request

18. **Open the pull request into `dev`.** It says:
    - what was built;
    - how it was tested;
    - every finding of the review and how it was handled;
    - every choice made for the owner;
    - what is still open.
19. **Watch the GitHub checks** until they pass, and fix anything that fails there.
20. **Ask the owner before merging.** The owner merges, or says to merge.
21. **After the merge,** bring the local `dev` up to date and delete only the local branch. The branches on GitHub stay until the owner removes them.

## All through the step

- Tell the owner when a decision is theirs, and report results as they are, failures too.
- Never put a secret, a prompt, a real name or a real address in the repository, which is public.
- Use the Python tests side by side (pytest-xdist) only after its license, age and upkeep are checked and it has been measured. If tests become unreliable that way, stop and tell the owner.
