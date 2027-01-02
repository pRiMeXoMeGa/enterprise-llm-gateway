# What each step built

This folder tells the story of the product, one step at a time, in plain words. You do not need to be a programmer to read it.

The [build plan](../build-plan/README.md) says what a step **should** build. The files here say what it **really** built, why, how we checked it, and what was left for later.

| Step | What it is about | File |
| --- | --- | --- |
| 1.01 | Making the drawings, the database plan and the API plan agree | [step-01.01.md](step-01.01.md) |
| 1.02 | The basic frame: folders, settings and one start command | [step-01.02.md](step-01.02.md) |
| 1.03 | Built-in stand-ins, so nobody needs an outside account | [step-01.03.md](step-01.03.md) |
| 1.04 | One safe door into the database, the region lock and the change log | [step-01.04.md](step-01.04.md) |
| 1.05 | Accounts with an email address and a password | [step-01.05.md](step-01.05.md) |
| 1.06 | Staying signed in safely, and seeing your devices | [step-01.06.md](step-01.06.md) |
| 1.07 | A second lock on the door, and the very first administrator | [step-01.07.md](step-01.07.md) |
| 1.08 | Signing in with your company's Microsoft account | [step-01.08.md](step-01.08.md) |
| 1.09 | Customers, their people, their roles and invitations | [step-01.09.md](step-01.09.md) |
| 1.10 | Projects, teams, and accounts for applications | [step-01.10.md](step-01.10.md) |
| 1.11 | The change log, and proof that nobody changed it | [step-01.11.md](step-01.11.md) |
| 1.12 | The website, signing in, and your own account | [step-01.12.md](step-01.12.md) |
| 1.13 | Pages for people, projects, teams, settings and the audit log | [step-01.13.md](step-01.13.md) |
| 1.14 | Provider accounts and their secrets, kept safe and changed without stopping | [step-01.14.md](step-01.14.md) |
| 1.15 | Models: finding them, testing what they can do, pricing them with a second person, and retiring them | [step-01.15.md](step-01.15.md) |
| 1.16 | Prices over time, the cost calculator, price files, exchange rates and the cost of our own servers | [step-01.16.md](step-01.16.md) |
| 1.17 | Settings sent to every copy of the Gateway, signed and checked, and the frame of the Gateway | [step-01.17.md](step-01.17.md) |
| 1.18 | Keys and tokens for applications, and the list of models a key may use | [step-01.18.md](step-01.18.md) |
| 1.19 | The first answers from a model, normal and streamed, with their exact cost | [step-01.19.md](step-01.19.md) |
| 1.20 | Answers in OpenAI's newer Responses format, and embeddings, with translation between the two formats | [step-01.20.md](step-01.20.md) |
| 1.21 | Claude, from Anthropic and from Microsoft Foundry (part 1); Amazon comes in part 2 | [step-01.21.md](step-01.21.md) |

A new file is added at the end of every step, named after the step: `step-01.09.md`, `step-01.10.md` and so on.

## A few words used in these files

| Word | What it means here |
| --- | --- |
| Gateway | The part that passes a company's questions to AI models and brings back the answers |
| Control | The part where people sign in, change settings and see reports |
| Customer, or organization | One company that uses the product. Companies must never see each other's data |
| Region | The area of the world where a copy of the product runs, such as the UAE or the EU. Data must stay inside it |
| Test | A small program that checks that something works, and fails loudly when it does not |
| Pull request | A packet of changes that the owner looks at and accepts before it becomes part of the product |
