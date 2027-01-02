# Step 1.20: The Responses format and embeddings

**Finished:** January 2, 2027 · **Pull request:** to follow · **Plan:** [release 1, step 1.20](../build-plan/release-1.md#120-responses-format-and-embeddings)

## In one sentence

Applications can now also use OpenAI's newer Responses format and turn text into vectors, and a model can be used in either chat format, even if its provider speaks only one.

## Why this step was needed

Step 1.19 opened one door: chat. But many newer tools speak OpenAI's Responses format, and search tools need embeddings, the lists of numbers that let a computer find texts with a similar meaning. Without these two doors, a company would still need to go around the Gateway for some of its work, and that work would have no controls and no cost.

## What we built

**A door for the Responses format.** `POST /v1/responses` takes a question in this format and answers in it, all at once or event by event. The same checks apply as for chat: the key, the model, the size, and whether the model can do what is asked. Things that need the provider to keep the conversation, such as `store: true` or continuing an earlier answer by its number, are refused, because the Gateway never lets a provider keep data.

**A door for embeddings.** `POST /v1/embeddings` turns one text, or up to 2,048 texts, into vectors, with the exact cost. If a request names a backup model, it must make vectors of the same kind, because mixing two kinds would spoil a search index.

**One model, both formats.** When a model's provider speaks only one of the two chat formats, the Gateway translates the question and the answer, word by word for streams too. The answer then says so in a warning. Something the other format cannot say, such as asking for two answers at once, is refused by name, rather than quietly changed.

**The check of the API file, against the real Gateway.** Until now, the check of the API file asked a stand-in that only replays the examples. Now it can also ask a real Gateway, with the same official OpenAI library and the same questions. A test does this for every change.

**A more faithful test model.** The official library found that the built-in test model left out some events of a Responses stream that OpenAI sends. It now sends them all, and it counts the instructions, as a chat counts its first message.

## How we know it works

- The official OpenAI library gets answers in the Responses format, all at once and event by event, and checks that each event comes in its right place. It gets embeddings too.
- The same conversation, asked in both formats, and of a provider that needs translation, gives the same token counts and the same cost.
- Translation is checked field by field in both directions: tools, pictures, tool results, output limits, reasoning levels and answer formats.
- The check of the API file passes against the real Gateway, for all five operations.
- Faults were made on purpose, such as choosing translation when it is not needed, or not checking the kind of vectors. A test caught each one.

## What the review found

To follow.

## Left open

- Retries and backup models come in step 1.24; until then a named backup for embeddings is only checked.
- The other providers, with their own formats, come in step 1.21.

## Where to find it

- The two new formats of requests: `services/gateway/src/llm_gateway/chat_request.py`
- The checks, for all three operations: `services/gateway/src/llm_gateway/call/check.py`
- The providers' formats: `services/gateway/src/llm_gateway/adapters/openai_responses.py` and `openai_embeddings.py`
- Translation between the two chat formats: `services/gateway/src/llm_gateway/adapters/translate.py`
- Choosing the format, and streams of both formats: `services/gateway/src/llm_gateway/call/route.py` and `reply.py`
- The tests: `services/gateway/tests/test_responses.py`
