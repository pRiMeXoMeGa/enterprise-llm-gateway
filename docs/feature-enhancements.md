# Feature enhancements

Ideas for later, recorded on December 28, 2026. None is approved or scheduled. The agreed plan is still the 47 features in the [feature list](feature-list.md).

The letter E keeps these numbers separate from feature numbers. When an idea is chosen, it gets a feature number and a release.

| No. | Enhancement | What it adds | Size | Current view |
| --- | --- | --- | --- | --- |
| E1 | MCP gateway, earlier | Move feature 28 from release 3 to release 2 | Large | Worth adding |
| E2 | Knowledge base (RAG) | Answers from the company's own documents, with sources | Large | Worth adding |
| E3 | Document reading | Clean text from scans and PDFs | Medium | Worth adding |
| E4 | Company chat app | A private chat page for all staff | Large | Worth adding |
| E5 | Assistant builder | Shared assistants for a team or task | Medium | Worth adding |
| E6 | Agent-to-agent gateway | Control over which AI agents can call each other | Medium | Later |
| E7 | Teams and Slack bot | Assistants inside chat tools | Small | Later |
| E8 | Automatic model choice | Easy questions go to cheaper models | Medium | Later |
| E9 | Skills library | Shared, approved instructions for agents | Small | Later |
| E10 | Memory | Remembers a person between chats | Medium | Later |
| E11 | Web search | Current information from the internet | Medium | Later |
| E12 | Drag-and-drop workflow builder | Build AI processes without code | Large | Skip for now |
| E13 | Running AI-written code | Calculations and file work in a sealed space | Large | Skip for now |
| E14 | Training our own models | Models adjusted with company data | Large | Skip for now |

E2 to E5 would turn the gateway into a wider AI platform. All of them rely on the sign-in, permissions, budgets and logs from release 1, so release 1 comes first.

## Worth adding

### E1. MCP gateway, earlier

AI agents reach tools such as Jira or a database through the gateway, instead of connecting to each one directly.

- **Includes:** list of approved tools, permission for each tool, logs, and a person's approval for risky actions
- **Why it is easier now:** the [July 2026 version of MCP](https://blog.modelcontextprotocol.io/posts/2026-07-28/) no longer keeps sessions open, so any copy of the Gateway can answer any call
- **Watch out for:** a tool can change real data, so read and write permissions must be separate; tools must also follow the region rule
- **Depends on:** 4, 5, 11, 20
- **Decision needed:** release 2 or release 3

### E2. Knowledge base (RAG)

People upload documents and ask questions about them. The gateway finds the matching passages and gives them to the model.

- **Includes:** upload, automatic updates, search by meaning and by keyword, answers with links to their sources
- **Main rule:** a person gets answers only from documents that person is allowed to open
- **Watch out for:** we would store customers' documents, not only pass requests along, which brings more duties for privacy, deletion and backups
- **Seen in other products:** [Kong](https://developer.konghq.com/ai-gateway/policies/ai-rag-injector/) and [LiteLLM](https://docs.litellm.ai/docs/guides/retrieval_knowledge)
- **Depends on:** 3, 4, 9, 20, 47 and E3

### E3. Document reading

Scans, photos and PDFs become clean text that a model can use, including tables.

- **Includes:** text recognition in Arabic and English, tables, malware scan, file size limits
- **Watch out for:** the reading model must also run inside the region
- **Depends on:** 9, 20, 38

### E4. Company chat app

A private chat page for every employee, not only developers. It gives staff an approved place to use AI.

- **Includes:** chat history, file upload, shared chats, use on a phone
- **Different from the playground (16):** simple, with no technical settings
- **Watch out for:** many more users, so support and accessibility matter more
- **Depends on:** 1, 4, 13, 20

### E5. Assistant builder

A team saves instructions, a model, documents and tools as one assistant, such as "HR helper".

- **Includes:** sharing, versions, approval before company-wide use, cost for each assistant
- **Watch out for:** an assistant must never show more than the person asking is allowed to see
- **Depends on:** 36, E1, E2, E4

## Later

### E6. Agent-to-agent gateway

Controls which AI agents can call each other, using the shared A2A standard.

- **Includes:** list of agents with owners, permissions, limits, and a record of each call
- **Seen in other products:** [LiteLLM](https://docs.litellm.ai/docs/a2a.md)
- **Depends on:** 28, 44

### E7. Teams and Slack bot

People ask an assistant from Microsoft Teams or Slack.

- **Watch out for:** messages also pass through the chat tool, which may keep them outside the region
- **Depends on:** 1, E5

### E8. Automatic model choice

The gateway judges how hard a request is and picks a suitable model.

- **Different from routing rules (22):** no rules to write
- **Watch out for:** a wrong choice lowers quality without anyone noticing, so it needs quality scoring first
- **Depends on:** 22, 29, 45

### E9. Skills library

Teams share tested instructions that agents and coding assistants can load.

- **Includes:** versions, approval, permissions, usage
- **Depends on:** 36, 42

### E10. Memory

An assistant remembers useful facts about a person between chats.

- **Main rule:** off by default; each person can see, correct and delete what is remembered
- **Watch out for:** it stores personal data and may hold sensitive details
- **Depends on:** 20, E4

### E11. Web search

A model can look up current information.

- **Watch out for:** search terms may leave the region, so it stays off in the UAE copy unless a provider inside the UAE is found; web pages can also contain harmful instructions
- **Depends on:** 20, 28, 43

## Skip for now

### E12. Drag-and-drop workflow builder

People connect boxes on a screen to build an AI process.

- **Why skip:** it is a separate product, and existing workflow tools can already call the gateway through its API
- **Look again when:** several customers ask for it

### E13. Running AI-written code

A model writes code, and the gateway runs it to calculate something or prepare a file.

- **Why skip:** running unknown code is a high security risk and needs a fully sealed environment
- **Look again when:** E4 is in use and people need file work

### E14. Training our own models

A model is adjusted with the company's own examples.

- **Why skip:** it is costly, few customers need it, and good prompts with a knowledge base often give enough
- **Look again when:** quality scoring (29) shows a gap that prompts cannot close
