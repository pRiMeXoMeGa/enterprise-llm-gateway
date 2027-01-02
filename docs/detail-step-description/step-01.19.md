# Step 1.19: The first answer, with streaming

**Finished:** January 2, 2027 · **Pull requests:** [#118](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/118) and [#119](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/119) · **Plan:** [release 1, step 1.19](../build-plan/release-1.md#119-first-answer-chat-with-streaming)

## In one sentence

An application can now ask a model a question through the Gateway and get its answer, all at once or word by word, with the exact cost of that answer.

## Why this step was needed

Everything before this step prepared the way: companies, keys, providers, models and prices. But no question could yet reach a model. This is the step where the product first does its main job. An application sends a question in OpenAI's format, which most tools already speak, and the Gateway checks it, sends it to a model the company may use, in the company's region, and passes the answer back.

## What we built

**One door for chat.** `POST /v1/chat/completions` takes a question in OpenAI's format. Because the format is the same, an application can use the official OpenAI libraries and only change the address and the key.

**Checks before anything is sent.** The Gateway reads the question only after the key is known, and only up to a size limit of 20 MB. A field it does not know, or a value of the wrong kind, is refused by name. The model must be one the project and the key may use. A question the model cannot handle, such as a picture for a model that only reads text, or one clearly too long for it, is refused before it costs anything.

**Adjust or refuse.** When a question asks for more than the model can give, such as a longer answer than it allows, each project chooses: the Gateway either adjusts the question and says so in a warning, or refuses it. Tools and pictures a model cannot take are always refused.

**Only where the region allows.** The question goes only to an address the region lists, or to the company's own server, after every address the name leads to was checked. Providers are always told not to store it.

**The answer, with its cost.** Every answer carries a `gateway` part: the request's number, the model, the provider, the region, how many tries it took, every warning, and the exact cost. The cost uses the company's own contract price if there is one, or else the public price. When part of the price is unknown, the cost says so instead of showing $0.

**Word by word.** With `stream: true`, the answer arrives piece by piece, as the model writes it. The last piece carries the `gateway` part with the exact cost, because the Gateway always asks the provider for its token counts.

**Time limits.** The Gateway waits at most 60 seconds for the first words, at most 30 seconds of silence in the middle of an answer, and at most 120 seconds for the whole question. A stream that falls silent, breaks or is cut off ends with a clear error that the OpenAI libraries understand.

**A caller who leaves.** If the application goes away before the answer is finished, the Gateway stops the model, so nobody pays for words nobody reads. What was already used is counted.

**The test model behind the Gateway.** The built-in test model no longer has a door of its own. Like any provider, it is reached through the Gateway, with a key.

## How we know it works

- The official OpenAI library for Python gets an answer with its exact cost, all at once and word by word, and reads the Gateway's errors. The library for JavaScript does the same on the real product.
- A company can never reach another company's model; it is "not found", as if it did not exist.
- Nothing leaves the region: a wrong address, a name that leads into a private network, or one that leads to the cloud machine's key service, is never called.
- The cost is exact to ten decimals, and a contract price wins over the public price.
- No question, answer or key reaches the log.
- Streams that are slow, silent, broken, cut off or without counts each end with the right error code.
- A caller who leaves, during a stream or while waiting, stops the model, and what was used is counted.
- Faults were made in the new code on purpose, such as a watcher that never stops the model and a silence with no end. A test caught each one.
- Time added by the Gateway: 95% of answers within 13 ms, and of streams within 22 ms, against a 30 ms limit.
- On the real product, started with one command: a key made in the website asks a test model through the Gateway, and the cost equals the tokens times the price the finance admins set.

## What the review found

Part 1 was reviewed three times. The first look found 11 problems and the second 4 more; the third found none. Among them:

- **A model name two providers share** was listed, but a call to it was refused.
- **Arabic and Chinese counted as 3 to 6 times too long**, and pictures as text, so good questions could be refused as too long.
- **Odd input and odd provider answers crashed** with an error that libraries try again, so one answer could be paid for three times.
- **The question was read before the key was checked.**

Part 2 was reviewed three times too. The first look found 5 problems, the second 1 more, and the third none. The most important:

- **A caller who left in the middle of a stream did not stop a real provider.** The Gateway cancelled its work twice, and the second cancel kept the connection to the provider from closing, so the model wrote on to its end and the company paid for words nobody read. Now the call is stopped once, and closing cannot be interrupted. A test with a real streaming server as the provider shows it stops at once.
- **A caller who stopped reading escaped the time limit.** Now the call ends at the limit, and the connection is closed a few seconds later.
- **A caller who left at the wrong moment could stop the record of the call.** Now the last two steps always run to their end.
- **With two answers at once,** one answer's words could come out of order, and **looking up the provider's address** did not count within the time limits. Both are fixed.

## Left open

- Whether some versions of Ollama read only the older name of the output limit. This needs a live Ollama to check.
- Nothing is saved or reserved yet: steps 1.23 and 1.26 record each call and take its cost from the budget.

## Where to find it

- The nine steps of a call: `services/gateway/src/llm_gateway/call/`
- The checks before sending: `services/gateway/src/llm_gateway/call/check.py` and `chat_request.py`
- The provider's format: `services/gateway/src/llm_gateway/adapters/openai_chat.py`
- Calling providers, with the time limits: `services/gateway/src/llm_gateway/providers.py` and `limits.py`
- Streams and the reply: `services/gateway/src/llm_gateway/call/reply.py`
- A caller who leaves: `services/gateway/src/llm_gateway/calls.py`
- Where a provider call may go: `packages/shared/src/llm_shared/provider_route.py`
