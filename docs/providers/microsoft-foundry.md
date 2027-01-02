# Connect Microsoft Foundry

One Foundry resource can hold models from several makers. The Gateway reaches each one in its own format, on the
same address:

| Model | Format the Gateway sends | Path on the resource |
| --- | --- | --- |
| GPT | Chat Completions or Responses | `/openai/v1/chat/completions`, `/openai/v1/responses` |
| Embeddings | Embeddings | `/openai/v1/embeddings` |
| Claude | Messages, Anthropic's format | `/anthropic/v1/messages` |

Applications keep using the Gateway's own format. A chat request to Claude is translated, exactly as for
[Claude from Anthropic](anthropic.md): the same rules, refusals, counts and finish reasons apply.

## Where it can be used

Azure names each resource freely, such as `example-trading.services.ai.azure.com`, so the address does not show
where it runs. That is why no region file lists Foundry. Whoever runs a copy adds each resource's **exact
address** to their own region file, after checking where it processes requests. A pattern that would allow every
Foundry address is never used.

- **GPT:** choose a deployment that processes in one region, not a global one. Confirm the model is offered
  there.
- **Claude:** found only for the US, checked on December 28, 2026. See
  [Claude in Microsoft Foundry: where it runs](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/claude-models-hosting-comparison).

See [What runs inside each region](../architecture/providers.md#what-runs-inside-each-region).

## Connect it

1. Add the resource's exact address to `provider_hosts` in your own region file, and its place to
   `approved_locations`. The platform owner then approves the place.
2. In the Azure portal, copy one of the resource's keys.
3. In the website, go to **Providers**, add a subscription for Microsoft Foundry, then an account:
   - **Connection:** Microsoft Foundry
   - **Address:** the resource's address
   - **Path:** leave it empty. Each format has its own path, shown above.
   - **Sign in with:** API key, then paste the key. It goes straight into the vault and is never shown again.
4. The account is tested with one free call that lists the models.
5. In Foundry, **name each deployment exactly as the model**, which is what Foundry suggests. The Gateway sends
   only names from the catalog, so a call never reaches a model that was not allowed or priced.
6. Under **Models**, add each model and choose its **maker**: OpenAI for GPT, Anthropic for Claude. A name that
   starts with `claude` is set to Anthropic at first. An embedding model needs no choice. Through the API, the
   formats are `chat_completions` and `responses` for GPT, `embeddings` for embeddings and `messages` for Claude;
   a format the account cannot speak is refused.

## How the key is sent

The same key, in the header each maker's format reads: `api-key` for GPT and embeddings, `x-api-key` for Claude.
Never in the web address. No API version is needed for GPT: the Gateway uses Foundry's version 1 paths. Claude gets
the same version of Anthropic's API as at Anthropic.

## Not yet

- Signing in with the cloud identity instead of a key comes in part 2 of step 1.21. Some Claude models, such as
  the Mythos models, take no key at all, so they wait for it.
- The ability test works for GPT and embeddings. For Claude it comes in part 2; until then, its abilities come
  from the catalog.
- Foundry's list of models shows the models it offers, not the deployments made from them.

## Sources

- [Foundry's version 1 API](https://learn.microsoft.com/en-us/azure/foundry/openai/api-version-lifecycle)
- [Claude in Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-claude)
- [Claude in Microsoft Foundry: where it runs](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/claude-models-hosting-comparison)
