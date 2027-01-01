# Build plan

The complete plan for building the product with Claude Code: 80 steps in three releases, plus a plan for the 14 later ideas. It turns the agreed documents into small pieces of work, each with a clear end.

| File | What it holds |
| --- | --- |
| [Design corrections](design-corrections.md) | 21 mismatches, solved in step 1.01 |
| [Release 1](release-1.md) | 36 steps: the core product, ready to fork and use |
| [Release 2](release-2.md) | 29 steps: enterprise depth |
| [Release 3](release-3.md) | 15 steps: agents, quality, forecasts and trust |
| [Later ideas](enhancements.md) | E1 to E14, none approved yet |
| [Progress](progress.md) | What is done |
| [How a step is built](step-workflow.md) | Every point of a step, from the first reading to the merge |
| [Coverage](coverage.md) | Which step builds each feature and page |

## For the owner: how to start

Open the repository in Claude Code. It reads [CLAUDE.md](../../CLAUDE.md) by itself. Then copy one of these messages.

**First step**

```text
Read CLAUDE.md and docs/build-plan/README.md. Then do step 1.01 only.
Show me your plan for this step before you change anything.
```

**Next step**

```text
Look at docs/build-plan/progress.md and do the next open step.
Show me your plan first. Stop when the step is done.
```

**After a break**

```text
Look at docs/build-plan/progress.md, the last commits and any open branch.
Tell me where we are, then finish the open step.
```

**Independent check**

Claude Code runs it by itself at the end of every step (item 10 below). To run it again at any time:

```text
Use the code-reviewer agent to review step 1.06.
```

The agent is defined in [.claude/agents/code-reviewer.md](../../.claude/agents/code-reviewer.md). It reads the step's branch as if someone else had written it, runs all checks, tries to break it, and changes nothing.

Tips:

- One step for each session keeps the work focused. Large steps may need several sessions.
- The independent check runs after every step. Read its findings in the pull request, most of all in Part B and Part D, because mistakes there cost the most.
- Look at the pages yourself after 1.12, 1.13, 1.28 and 1.34.
- Claude Code can build all of release 1 without any provider account. Real accounts are only needed for the live tests.

## For Claude Code: how to do a step

The short version follows. Every point in detail, from the first reading to the merge, is in [How a step is built](step-workflow.md).

1. Read the step, the steps it needs, and every document it links to.
2. Write a short plan: files, tests, and open questions. Ask the owner only what the documents do not answer.
3. Make a branch named after the step, such as `step-1.05-accounts`.
4. Write the tests from the step first, then the code.
5. Run all checks, also those of earlier steps.
6. Start the product and use the new part the way a person would. For pages, compare with the picture in `diagrams/screens/`, on computer and phone size.
7. Update the documents if something turned out different. Update the API file and release notes.
8. Tick the step in [Progress](progress.md) and add notes for later steps.
9. Write a file named after the step, such as `docs/detail-step-description/step-01.06.md`, in plain, everyday words: what was built and why, how it was checked, the owner's choices, and what is left for later. Add it to that folder's README.
10. Ask the code-reviewer agent to review the step's branch against `dev`. Check each finding yourself. Fix every real one with a test that fails first, run all checks again, and update the documents. If a finding is wrong or belongs to a later step, say why.
11. Open a pull request that says what was built, how it was tested, what the review found and how each finding was handled, and what is still open. Stop and wait for the owner.

## How to read a step

| Line | Meaning |
| --- | --- |
| Features | Numbers from the [feature list](../feature-list.md) |
| Size | Small, medium or large, compared with the other steps |
| Needs | Steps that must be finished first |
| Tables | Tables that this step uses for the first time |
| Operations | Names from `api/control.openapi.yaml` or `api/gateway.openapi.yaml` |
| Pages | File names in `design/`, without `.dc.html`. Pictures are in [Screens](../screens.md) |
| Done when | One sentence that must be true |

## A step is finished when

- [ ] Its "Done when" is true, and someone else could repeat the proof
- [ ] All tests of this step and all earlier steps pass
- [ ] Every new operation has its permission, its audit entry and its test with two customers
- [ ] Every new page works on a phone, with a keyboard, in dark, and from right to left
- [ ] No secret, prompt or private address appears in code, logs, tests or pictures
- [ ] The product still starts from a fresh fork with one command and no outside account
- [ ] The documents describe what was really built
- [ ] Its plain-words description is in `docs/detail-step-description/`
- [ ] The code-reviewer agent has reviewed the branch, and every finding is fixed or explained in the pull request

## When documents disagree

The higher one wins. Tell the owner, and correct the other one.

1. [Decisions](../decisions.md)
2. [Security plan](../security-plan.md) and [Design rules](../design-rules.md)
3. `database/schema.sql` and the files in `api/`
4. The other documents
5. The pictures. Names and numbers in them are made up
