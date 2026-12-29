# Later ideas: E1 to E14

A build plan for the 14 ideas in [Feature enhancements](../feature-enhancements.md). **None is approved.** Do not start one until the owner names it. When that happens, give it a feature number and a release in the [feature list](../feature-list.md).

Each idea starts with step 0: design tables, operations and pages, check the current documents of every product and standard named here, and get the owner's approval. The rules in [How to use this plan](README.md) apply to all.

## Suggested order

| Order | Idea | Why here |
| --- | --- | --- |
| 1 | E1 MCP gateway, earlier | Can replace steps 3.05 to 3.07 and be ready sooner |
| 2 | E3 Document reading | E2 needs it |
| 3 | E2 Knowledge base | E5 needs it |
| 4 | E4 Company chat app | The place where most people use the rest |
| 5 | E5 Assistant builder | Joins prompts, documents, tools and chat |
| 6 | E7, E6, E9, E10, E8, E11 | Each only when someone asks for it |
| 7 | E12, E13, E14 | Current advice is to skip them |

## Worth adding

### E1. MCP gateway, earlier

**Size:** Large · **Needs:** 1.36, 2.05 · **Decide first:** release 2 or release 3

**Build**

1. Move steps [3.05, 3.06 and 3.07](release-3.md#part-c-agents-and-tools) into release 2, after the guardrail checks.
2. Start with tools that only read. Add tools that change data after the approval flow has been used for a while.
3. Offer two tools of our own as examples: search the audit log, and show own usage.

**Tests**

- All tests of steps 3.05 to 3.07.

**Done when:** those three steps are done, and release 3 no longer lists them.

### E2. Knowledge base

**Size:** Large · **Needs:** 2.05, 2.24, E3 · **Decide first:** which sources come first, and how long documents are kept

**Build**

1. **Storage:** collections that belong to a project or team, with owner, data level and retention. Files are encrypted. Search data sits in PostgreSQL with a vector extension, so no new product is needed at the start.
2. **Reading:** upload, read text through E3, cut into passages, create embeddings with a model inside the region. Repeat only for changed documents.
3. **Automatic updates:** a folder in cloud storage and SharePoint first. Deleted and changed documents follow within an hour.
4. **Search:** by meaning and by word together, then ranking from step 2.24. Arabic and English.
5. **Rights:** each passage keeps the rights of its document. They are checked again at the moment of the question.
6. **Answers:** with links to the exact place. Says "I did not find this" when nothing fits.
7. **Use:** through the API with a collection name, in the playground and in E5.
8. **Pages:** collections, documents with state, search test, quality test.

**Tests**

- A person who loses access to a document gets no answer from it on the next question.
- Two customers with equal documents never share a passage.
- Hidden instructions in a document do not change the answer.
- 100 fixed questions with known sources: the share found is in the documents.
- Deleting a document removes text, passages, search data and later also backups.

**Done when:** answers name their sources, and the rights tests are part of every change.

### E3. Document reading

**Size:** Medium · **Needs:** 2.05, 2.21, 2.23 · **Decide first:** which reading model runs inside the region

**Build**

1. An operation that takes PDF, scan, photo, Word, Excel or PowerPoint and returns clean text with headings, tables and page numbers.
2. Direct text where a file has it, text recognition where it does not. Arabic, English and mixed pages.
3. Limits for size and pages, scan for harmful files, locked and broken files with a clear error.
4. Large files run as a batch job from step 2.21. Price by page.
5. A page to try a file and compare picture and text side by side.

**Tests**

- A fixed set: clean, crooked, handwritten, two columns, large tables, Arabic. Results are in the documents.
- Files that try to use up memory are stopped.

**Done when:** a scanned Arabic contract with a table becomes usable text.

### E4. Company chat app

**Size:** Large · **Needs:** 2.05 · **Decide first:** own web address or part of the admin website, and who may use it

**Build**

1. Own simple website in `web/chat`, with the same sign-in and look. No technical words or settings.
2. Chats with history, search, folders, rename, delete, and temporary chats that are not kept.
3. Upload of pictures and documents. Copy, edit, ask again, stop.
4. Sharing with named people or a team, never with the public.
5. Chosen models with plain names and one sentence each. Budget for each person, with a friendly message at the end.
6. Works on a phone as an app from the browser. Arabic from the start.
7. For administrators: numbers of use, company notice, rules for keeping chats. Reading chats of others needs the prompt reader role.

**New tables:** chats, chat messages, shares, files

**Tests**

- 1,000 people at the same time. Full accessibility check with a screen reader.
- A shared chat shows no file that the reader may not open.

**Done when:** a person without training asks a question about an uploaded file within two minutes.

### E5. Assistant builder

**Size:** Medium · **Needs:** 2.12, E1, E2, E4 · **Decide first:** who may publish for the whole company

**Build**

1. An assistant joins a name, instructions from the prompt library, model, collections, tools and example questions.
2. Draft, test beside the earlier version, share with a team, approve for everyone, take back.
3. The assistant always acts with the rights of the person asking.
4. Cost, use, ratings and unanswered questions for each assistant.
5. An assistant without an owner is paused.

**New tables:** assistants, assistant versions, shares

**Tests**

- The same assistant gives two people different answers when their rights differ.

**Done when:** an HR team builds and publishes a helper without a developer.

## Later

### E6. Agent-to-agent gateway

**Size:** Medium · **Needs:** 3.07, 2.07 · **Start when:** two teams run agents that must call each other

**Build**

1. Read the current A2A standard. Register agents with owner, abilities and address.
2. Rights for each pair of agents. Limits for depth, time and cost across the whole chain.
3. One timeline for all calls of a chain, with cost for each agent.
4. The person at the start of a chain sets the highest rights for all agents in it.

**Tests**

- Agents that call each other in a circle are stopped.

**Done when:** a chain of three agents is visible, limited and stoppable as one.

### E7. Teams and Slack bot

**Size:** Small · **Needs:** E5 · **Decide first:** if messages may pass through the chat tool, which can store them outside the region

**Build**

1. Teams first, then Slack. People are matched through company sign-in, never by name.
2. Choose which assistants appear. Answers in the same thread, with sources.
3. Off for higher data levels. A clear text about where messages go.

**Tests**

- An unknown person gets no answer. A removed person loses access at once.

**Done when:** an assistant answers in a Teams channel with the rights of the person asking.

### E8. Automatic model choice

**Size:** Medium · **Needs:** 3.04, 3.09 · **Start when:** scores exist for the most common tasks

**Build**

1. A small model inside the region judges kind and difficulty of a request.
2. Choose among allowed models by expected quality, cost and delay. The reply says which model answered and why.
3. Trial mode that only records the choice, then a slow start through step 2.14.
4. A fixed share always goes to the best model, to measure the loss.

**Tests**

- On the test sets, quality stays within the limit set by the owner, and the saving is real after the cost of the judging model.

**Done when:** the page shows saving and measured quality side by side.

### E9. Skills library

**Size:** Small · **Needs:** 2.12, 3.10 · **Start when:** several teams use agents or coding assistants

**Build**

1. Skills as folders of instructions and files, with versions, owner, approval and rights.
2. Load through the API and through a command-line tool.
3. Check for secrets and harmful instructions before approval. Usage by team.

**Tests**

- A changed file without approval is not delivered.

**Done when:** a coding assistant loads an approved skill and its use is counted.

### E10. Memory

**Size:** Medium · **Needs:** 2.05, E4 · **Decide first:** a legal check, because it stores personal data

**Build**

1. Off by default. A person switches it on, sees every remembered fact with its source, corrects or deletes it.
2. Never remember health, religion, money or passwords. Checked by the guardrails.
3. Separate for each assistant. Facts end after a set time.
4. Leaves with the person: removal deletes everything.

**Tests**

- One person's fact never appears in another person's chat.
- Text in a document cannot plant a memory.

**Done when:** a person can see and delete everything the product knows about them in one place.

### E11. Web search

**Size:** Medium · **Needs:** 3.06, 2.17 · **Decide first:** a search provider that works inside the region. In the UAE copy it stays off until one is found

**Build**

1. Search as a tool with rights, limits and price. Allowed and blocked websites.
2. Hide personal data in search words. Show the person what was searched.
3. Pages are read as untrusted text, without scripts, and never start an action.
4. Answers with links and dates.

**Tests**

- Pages with hidden instructions do not change what the model does.
- With data level confidential or higher, no search leaves the product.

**Done when:** an answer shows its sources, and the region test still passes.

## Skip for now

The owner's current decision is not to build these. The plan is here so the idea is complete.

### E12. Drag-and-drop workflow builder

**Size:** Large · **Needs:** E5, 3.06 · **Look again when:** several customers ask for it

**First try without building it:** a guide and ready examples for existing workflow tools that call the Gateway API.

**Build, if chosen**

1. Boxes for model call, prompt, document search, tool, condition, loop, wait and approval by a person.
2. Test run with values at each box. Versions, approval, return to an earlier version.
3. Start by schedule, web call or file. Each run is limited like an agent.
4. A run survives a restart and continues at the same box.

**New tables:** workflows, workflow versions, workflow runs, run steps

**Tests**

- The server stops at every kind of box: no step runs twice if it changes something.
- Use with keyboard only.

**Done when:** a person without code builds a process with a condition and an approval.

### E13. Running AI-written code

**Size:** Large · **Needs:** E4, 3.06 · **Look again when:** the chat app is in use and people need file work

**Build, if chosen**

1. Design and outside security review before any code.
2. A new sealed environment for each run, with its own small virtual machine. No network, no secrets, limits for time, memory and disk, destroyed afterwards.
3. Python with a fixed list of libraries. Files go in and out through one checked door.
4. Separate servers, away from Gateway, Control and database.

**Tests**

- Known ways to break out, use up memory or reach the network all fail.
- An outside expert tests it before anyone uses it.

**Done when:** the outside test finds no way out.

### E14. Training our own models

**Size:** Large · **Needs:** 3.03, E2 · **Look again when:** scores show a gap that prompts and documents cannot close

**Build, if chosen**

1. Prove the need first: measure with a better prompt and with the knowledge base.
2. Collect examples with permission, remove personal data, keep a list of where each came from.
3. Train small additions to an open model on servers inside the region. Check its license.
4. Compare with the starting model on hidden tests, for quality and safety.
5. Publish through the catalog and a safe change. Show the full cost, including training and hosting.

**New tables:** training sets, training runs

**Tests**

- The model does not repeat private text from its examples.
- A person's examples can be removed, followed by new training.

**Done when:** the trained model is better by the amount agreed before, at a known price.
