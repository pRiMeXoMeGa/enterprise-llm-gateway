# Providers

The gateway works with many providers. An application uses one format and one key, and an administrator decides which provider answers.

## How one format reaches every provider

The Gateway API follows OpenAI's formats because most AI tools already speak them. This does not mean the models come from OpenAI. For each provider, a small adapter in the Gateway translates the request, the reply, the errors and the token counts.

| Provider | Models | Signs in with | Format the Gateway sends | Release |
| --- | --- | --- | --- | --- |
| OpenAI | GPT, embeddings | API key | Responses or Chat Completions | 1 |
| Anthropic | Claude | API key | Messages | 1 |
| Azure (Microsoft Foundry) | GPT, Claude, open models | Cloud identity or API key | Responses, Chat Completions or Messages | 1 |
| Amazon Bedrock | Claude, Nova and others | Cloud identity | Converse | 1 |
| Amazon SageMaker | Open models we host | Cloud identity | Chat Completions | 1 |
| Our own servers, with vLLM or Ollama | Open models we host | API key or private network | Chat Completions | 1 |
| Google | Gemini | Cloud identity or API key | Generate Content | 2 |
| Groq and others that copy OpenAI's format | Open models | API key | Chat Completions | 2 |

With a cloud identity, the Gateway receives short-lived access from the cloud itself, so there is no key to store or leak.

### How to connect each one

- [Claude from Anthropic](../providers/anthropic.md), from step 1.21
- [Microsoft Foundry](../providers/microsoft-foundry.md), with a key, from step 1.21. Its cloud identity comes in part 2
- OpenAI and our own servers: see [Regions](regions.md) for the addresses each region lists

## Rules for every adapter

- **Same meaning, or a clear refusal.** If a provider cannot do something, the caller gets a warning or an error, never a silent change.
- **Same token counts.** Claude and Bedrock leave cached tokens out of their input count, while OpenAI includes them. The Gateway adds them back, so costs compare fairly.
- **Same finish reasons and error codes.** For example, Claude's `end_turn` becomes `stop`.
- **Fallback between providers** happens only when the next model can do everything the request needs, such as images or tools.
- **Reasoning stays with its provider.** Hidden reasoning from one provider cannot be read by another, so a conversation that depends on it stays where it started.
- **Provider and maker are separate.** Claude from Anthropic and Claude from Bedrock are two entries, because price and region differ. Reports can group them by maker.

## Models we host ourselves

| Place | How it works | Paid by |
| --- | --- | --- |
| Microsoft Foundry Managed Compute | Microsoft runs the servers; the format matches OpenAI's | Graphics processor (GPU) per hour |
| Amazon SageMaker | We choose the server and model; [the format matches OpenAI's](https://docs.aws.amazon.com/sagemaker/latest/dg/realtime-endpoints-openai-compatible.html), for chat only | Server per hour |
| Our own cloud servers | We run vLLM or Ollama ourselves | Server per hour |

- **Prefer vLLM for live traffic.** It is built to answer many people at once. Ollama is convenient for development and small teams.
- **Ollama must stay on a private network.** Its own server [ignores the API key](https://docs.ollama.com/api/openai-compatibility), so anyone who can reach it can use it.
- **Ollama lacks some options,** such as `tool_choice` and several replies per request. The Gateway warns the caller.

### Counting the cost

A hosted server costs the same whether it is busy or idle. The gateway therefore keeps two figures:

1. An **internal rate** per token, set by finance and charged to each request, so budgets work as they do for other models.
2. The **real hosting cost** per hour.

Reports show the difference as idle cost. The two are never added together.

## What runs inside each region

Checked on December 28, 2026. Check again before each release.

| Provider | UAE | EU | India | US |
| --- | --- | --- | --- | --- |
| OpenAI | Selected models, after sales approval | Yes | `gpt-6-luna` | Yes |
| Claude, from Anthropic | No | No | No | Yes |
| Claude, from Azure | No | No | No | Yes |
| Claude, from Amazon Bedrock | No | Yes, Ireland and Stockholm | Yes, Mumbai and Hyderabad | Yes |
| GPT, from Azure | To confirm with Microsoft | To confirm per model | To confirm per model | To confirm per model |
| Open models, Foundry Managed Compute | No | Yes | No | Yes |
| Open models, Amazon SageMaker | Not now, see below | To confirm per server type | To confirm per server type | Yes |
| Open models, our own Azure servers | Yes, if Azure grants GPU servers | Yes | To confirm | Yes |

"No" means that no in-region option was found, not that one will never exist.

### Amazon's UAE region is not usable now

Amazon's UAE region was damaged in March 2026. Amazon's status notice says it is "currently unable to reliably support customer applications", and in September Amazon said that data held only in one of its three zones cannot be restored. The newest update found is from September 15, 2026.

- Do not place the UAE copy on Amazon, including Bedrock and SageMaker, until Amazon changes that notice.
- Check the [AWS Health Dashboard](https://health.aws.amazon.com/health/status) before deciding.
- It also shows that one site is not enough. Backups should be kept at a second place inside the UAE, such as another cloud region or provider.

### What this means for the UAE

1. **Fastest start:** OpenAI's UAE address, once approved.
2. **Most control:** open models on our own Azure servers in UAE North. Third-party price lists show H100 GPU servers there, but Azure must confirm that our account can have them. Running one all month is likely to cost several thousand US dollars.
3. **Claude:** no way was found to process it inside the UAE. It can be offered in the EU, India and US copies.

## Test results

All 6 checks passed on December 28, 2026. One request with an image, a tool and a tool result was translated for each kind of provider and accepted by the official OpenAI, Anthropic and Amazon libraries. The same call gave equal token counts for all three.

These checks ran without contacting any provider. Since step 1.21, the Gateway's own tests replay answers recorded in
each provider's exact format (`services/gateway/tests/recorded`), also without an account. A nightly test with real
accounts comes in part 2 of step 1.21, and runs only where keys are set.

```bash
pip install anthropic botocore openai pydantic
python3 api/tests/check_providers.py
```

## Sources

- [Claude in Microsoft Foundry: where it runs](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/claude-models-hosting-comparison)
- [Claude API data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)
- [Claude Sonnet 5 on Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5.html)
- [Foundry Managed Compute](https://learn.microsoft.com/en-gb/azure/foundry/concepts/managed-compute-overview)
- [OpenAI data residency guide](https://developers.openai.com/api/docs/guides/data-residency)
- [Amazon's September update, reported by Capacity](https://capacityglobal.com/news/aws-cannot-restore-access-to-data-centre-and-data-zone/)
- [Status of Amazon's UAE region, checked November 27, 2026](https://hiymah.com/insights/aws-uae-region/)
- [H100 servers in Azure UAE North, third-party list](https://northflank.com/cloud/azure/instances/Standard_NC40ads_H100_v5)
