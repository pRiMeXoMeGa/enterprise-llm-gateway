# Step 1.21: The other providers

**Part 1 finished:** January 2, 2027 · **Pull request:** part 1 [#122](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/122) · **Plan:** [release 1, step 1.21](../build-plan/release-1.md#121-the-other-providers)

This step is large, so it comes in two parts. Part 1 connects Claude from Anthropic, and Microsoft Foundry with a
key. Part 2 connects Amazon Bedrock and SageMaker, signing in with a cloud identity instead of a key, and a nightly
test with real accounts.

## In one sentence

Applications can now reach Claude, from Anthropic or from Microsoft Foundry, without changing anything on their
side: the Gateway speaks Claude's own language for them.

## Why this step was needed

Until now the Gateway could only talk to providers that copy OpenAI's way of asking. Claude uses a different one,
with its own words for the same things: its own names for the reasons an answer ends, its own way of counting
tokens, and its own errors. A company that wanted Claude would have had to go around the Gateway, and that work
would have had no controls and no cost.

## What we built

**A translator for Claude's language.** The Gateway turns each chat question into Claude's format and the answer
back, word by word for streamed answers too. Pictures, documents, tools and their results, stop words and thinking
levels all carry over. An application that uses the newer Responses format is translated twice, through the chat
format, and gets the same answer.

**The same counts and the same cost.** Claude counts the input it already had stored apart from the new input.
The Gateway adds the two back together, so "input" means the same for every provider, and each part is priced with
its own price, including the higher price for storing input for later.

**Clear refusals.** Claude cannot give several answers at once or the chance of each word, so such a request is
refused by name. Claude's newest version also refuses some settings that only nudge the model, such as
`temperature`. Each project chooses: remove them with a warning, or refuse the request.

**Claude only where its data may go.** Anthropic has one address for the whole world. By the owner's choice, only
the US copy lists it, and every call asks Anthropic to keep the processing inside the US. The EU, India and UAE
copies cannot send anything there.

**Microsoft Foundry.** One Foundry resource can hold GPT and Claude side by side. The Gateway reaches each in its
own format at its own path, with the same key in the header each one reads. Azure names its resources freely, so
the address does not show where it runs: by the owner's choice, each copy's owner adds the exact address of each
resource after checking, and no pattern that would allow every address is ever used.

**Control knows the new accounts.** The website can add an Anthropic or Foundry account and test it with one free
call. A connected model must name a format its account can speak, so a model can no longer be set up in a way that
would make every call fail.

## How we know it works

- Answers recorded in Claude's exact format, made from Anthropic's own examples, are replayed to the Gateway, so the
  tests need no account and no key.
- The same question with a picture and a tool is translated, and the answer, the tool call, the counts and the cost
  come back right, all at once and streamed, in both formats.
- Every finish reason and every error of Claude becomes the right one of ours, and the provider's own words never
  reach the caller.
- A stream that breaks, an error in the middle of a stream, a slow answer and no answer each end with the right
  error.
- A Foundry resource the region file does not list is never called, not even one with a similar name.
- A test keeps the formats Control allows and the formats the Gateway speaks the same.

## What the review found

The review found nothing that could send data out of its region, leak a key or crash, and 10 problems over two looks, all fixed
or written down:

- **Control could let a model list a format its account cannot speak,** next to one it can. Its ability test
  would then have called Anthropic in OpenAI's format, without asking Anthropic to keep the processing in the US.
  Now every format a model lists must be one its account speaks.
- **An empty count at the end of a stream wiped out the count from its start,** so the cost could come out too
  low. Now an empty count keeps the earlier one.
- **A streamed tool call without arguments** came back empty, where programs expect an empty object. Now it is
  an empty object, as without streaming.
- **A conversation Claude refuses,** such as one with an instruction in the middle, went to Claude and came back
  as a vague error. Now it is refused before it is sent, naming the message.
- **A speaker's name** was left out without a warning. Now there is one.
- **The website could not connect Claude.** It always asked for OpenAI's chat format. Now an Anthropic account
  connects in Claude's format by itself, and on Microsoft Foundry the person chooses the maker.
- **A stream that ended without its output count** was priced with a placeholder. Now it is the provider's error.
- Written in the Anthropic guide, not changed: the newest Claude models refuse a forced tool and switching
  thinking off, and a caller cannot yet switch on Claude's prompt cache.

## Left open

- Testing the abilities of a model that speaks only Claude's format comes in part 2, together with Amazon's
  format, because Control must then translate as the Gateway does. Until then its abilities come from the catalog.
- Amazon Bedrock, SageMaker, cloud identity for Azure and Amazon, and the nightly test with real accounts: part 2.

## Where to find it

- Claude's format: `services/gateway/src/llm_gateway/adapters/anthropic_messages.py`
- Which adapter serves which account: `services/gateway/src/llm_gateway/adapters/registry.py`
- Which header carries the key, and which formats each account speaks: `packages/shared/src/llm_shared/provider_route.py`
- The recorded answers: `services/gateway/tests/recorded`
- The tests: `services/gateway/tests/test_anthropic.py` and `test_azure_foundry.py`
- The guides: [Anthropic](../providers/anthropic.md) and [Microsoft Foundry](../providers/microsoft-foundry.md)
