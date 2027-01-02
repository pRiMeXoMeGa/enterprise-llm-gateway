# Connect Claude from Anthropic

Applications keep using the Gateway's own format, OpenAI's chat or Responses format. The Gateway translates each
request into Anthropic's format, called Messages, and translates the answer back.

## Where it can be used

Only in the **US** copy. Anthropic has one address for the whole world, `api.anthropic.com`. It can keep the
processing inside the US when asked, so the Gateway asks for that on every call. Anthropic offers no such option
for the UAE, the EU or India, so those copies do not list its address, and nothing can be sent there.

Checked on January 2, 2027. See [What runs inside each region](../architecture/providers.md#what-runs-inside-each-region).

## Connect it

1. Create an API key in the Claude Console, in a workspace that processes data in the US only.
2. In the website, go to **Providers**, add a subscription for Anthropic, then an account:
   - **Connection:** Anthropic
   - **Address:** `api.anthropic.com`
   - **Path:** `/v1`
   - **Sign in with:** API key, then paste the key. It goes straight into the vault and is never shown again.
3. The account is tested with one free call that lists the models. If the key works, the account is switched on.
4. Under **Models**, add each model the account offers, such as `claude-opus-5-6`, and choose the place
   **Anthropic, processing in the US only**. It is connected in Anthropic's format by itself.
5. Give the model an approved price, then switch it on.

## What works

| Works | How |
| --- | --- |
| Text, pictures and PDF documents | Pictures as data or as `https` links, documents as data |
| Tools and their results | Also one tool at a time. The newest Claude models refuse a forced tool (`tool_choice` `required` or a named tool); the caller then gets `invalid_request` |
| Streamed answers | Translated part by part into OpenAI's chat parts |
| Thinking levels | `reasoning_effort` becomes Anthropic's effort. The thinking itself stays with Anthropic; it is counted and paid, never shown |
| A fixed answer format | A JSON schema only |
| Stop words and an output limit | The output limit is required by Anthropic. Without one, the project's standard limit is sent |

## What changes, and what is refused

Anthropic's newest API version refuses `temperature` and `top_p` on every model, and it has no `seed` or
penalties. These are hints to the model, not part of the answer, so:

- a project that **allows changes** gets them removed, with a warning in the answer;
- a project that **refuses changes** gets the request refused with `model_mismatch`, naming the setting.

Always refused, because the answer would not mean the same: several answers at once (`n`), token probabilities
(`logprobs`), any JSON without a schema, sound and files kept elsewhere. An instruction in the middle of a
conversation, and an empty answer in its history, are refused too, naming the message, because Claude refuses
them.

Left out with a warning: a speaker's `name`, and an earlier answer's `refusal`, which Claude has no place for. An
earlier answer that was only a refusal keeps its words as the answer's text, also with a warning.

## Counts and cost

Anthropic does not include what it read from its cache, or wrote to it, in its input count. The Gateway adds both
back, so the input count means the same as for OpenAI. The cost uses the price of each part: new input, input read
from the cache, input written to the cache, and output.

## Finish reasons and errors

| Anthropic says | The caller sees |
| --- | --- |
| `end_turn`, `stop_sequence` | `stop` |
| `max_tokens`, `model_context_window_exceeded` | `length` |
| `tool_use` | `tool_calls` |
| `refusal` | `content_filter` |
| A schema not kept, a paused turn, a reason not known yet | `provider_error`: the answer is not passed on |
| 429, or 529 "overloaded" | `provider_busy`, with the time to wait |
| 404 | `model_retired` |

The provider's own words in an error are never passed on: they can repeat the prompt.

## Not yet

- The ability test does not work for Claude yet. It comes in part 2 of step 1.21. Until then, its abilities come
  from the catalog.
- Anthropic's own tools that run at Anthropic, such as web search, are refused, as for every provider in release 1.
- Claude's prompt cache cannot be switched on by a caller yet, as OpenAI's format has no way to say it. Input
  written to the cache is still counted and priced when Anthropic reports it.
- The newest Claude models cannot switch thinking off. Leave `none` out of such a model's thinking levels in the
  catalog, so the Gateway lowers or refuses it instead of sending it.
- A Responses request is checked after its translation to chat, so a refusal names the chat field, such as
  `response_format` for `text.format`.

## Sources

- [Messages API](https://platform.claude.com/docs/en/api/messages)
- [Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
- [Errors](https://platform.claude.com/docs/en/api/errors)
- [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)
