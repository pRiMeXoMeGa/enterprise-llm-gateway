# Regions

Each region runs a complete, separate copy of the product. The UAE copy is built first, followed by the EU, India and the US. More regions can be added in the same way.

## What stays inside a region

| Inside each region | Shared by all regions |
| --- | --- |
| Gateway and Control services | Source code |
| Admin website and its web address | Tested releases |
| Main database, fast store and event queue | Public model prices and capabilities |
| Users, sign-in records, keys and secrets | Public documentation |
| Prompts, replies, logs, reports and audit records | |
| Backups and the standby copy | |
| AI models | |

## Rules

- An organization belongs to one region, chosen when it is created. A company working in two regions has a separate organization in each.
- There is no shared database, no shared sign-in and no fallback between regions.
- Only a model that **processes** requests inside the region can be switched on. Storing data in the region is not enough.
- Every part refuses to start if a provider address or data store does not match its region. Control also refuses if the database belongs to another region, or holds an approved location or provider address that the region file does not list.
- The database accepts a model only if its processing location is on the approved list. See [Database](database.md).
- Network rules block calls to any address outside the approved list.
- A provider account whose address the region file does not list is saved, but switched off, and it cannot be switched on. Its test call never goes out.
- A model can be connected only if it answers from an approved location, is in the region's catalog and on the company's list, and it can be used only with an approved price. A copy for trying the product approves one more place at its first start, "this computer", for the test model. A real copy never has it.
- Email, alerts and error tracking follow the same rule, or carry no customer data.
- Staff who support several regions sign in to each one separately.

## Adding a region

One settings file describes each region. The code is identical everywhere. The files are in [`packages/shared/src/llm_shared/regions`](../../packages/shared/src/llm_shared/regions), one each for `uae`, `eu`, `india` and `us`. A deployment uses its own copy, named by `REGION_FILE`, with its own web address and the exact addresses of its data stores.

The file is the outer limit. The platform owner can switch on only the approved locations it lists, and an address counts as inside the region only if the file names it, or if it is a name inside the copy's own private network. A provider account is stricter: it may use only a name the file lists, in `provider_hosts`, or, for a model server of our own, in `own_server_hosts`. No other name in the private network, so no customer can point the product at the database or another internal service. A name made only of a number, such as `134744072` or `0x8080808`, is an IP address in disguise and is checked as one.

| Setting | Example for the UAE |
| --- | --- |
| Region name | `uae` |
| Web address | `uae.<product domain>` |
| Cloud location | Chosen in the deployment plan |
| Approved providers and addresses | Listed one by one |
| Approved models | Listed one by one, with the date they were checked |
| Data retention | Set by local rules |
| Default currency, time zone and language | AED, Asia/Dubai, English |

## Models that run inside each region

Checked on December 28, 2026. These are examples, not full lists, and providers change them often. Check again before each release.

| Region | Confirmed | Not suitable |
| --- | --- | --- |
| UAE | OpenAI through its UAE address, for selected models such as `gpt-5.6-luna` and `text-embedding-3-large`, after contacting its sales team. Open models on our own Azure servers in UAE North, if Azure grants GPU servers. | Anything on Amazon, whose UAE region is damaged. Claude, which has no in-region option there |
| EU | OpenAI through its EU address, which covers the EEA and Switzerland. Claude Sonnet 5 on Bedrock in Ireland and Stockholm. | The Bedrock `eu.` profile for strict EU-only data, because it can include Zurich and London |
| India | OpenAI `gpt-6-luna`. Claude Sonnet 5 on Bedrock through the `in.` profile, which uses only Mumbai and Hyderabad. | Other OpenAI models at the India address until confirmed |
| US | OpenAI through its US address. Claude from Anthropic, which is asked to process in the US on every call. Claude Sonnet 5 on Bedrock in N. Virginia, or through the `us.` profile. | Any profile that starts with `global.` |

See [Providers](providers.md) for every provider, including models we host ourselves.

### Still to confirm

- **Azure in UAE North:** sources disagree. Several say chat models process in the UAE only with reserved capacity, and that pay-as-you-go covers only embeddings and speech to text. Get written confirmation from Microsoft before using it.
- **Amazon in the UAE:** the region was damaged in March 2026 and Amazon says it cannot reliably support customers. Do not use it until that notice changes.
- **A second place in the UAE:** where backups and a standby copy go if one site is lost.
- **OpenAI in the UAE:** whether access is approved, and which models our account receives. Batch jobs and audio are storage-only there.
- **OpenAI tools:** Code Interpreter, File Search and remote MCP servers process only in the US and Europe, so the Gateway refuses them in release 1. See [API](api.md).
- **OpenAI account data:** its residency terms do not cover system data such as account, usage, billing and support records.
- **Local law:** a legal adviser should confirm the rules for each region. This document is a technical design, not legal advice.

### Sources

- [OpenAI data residency guide](https://developers.openai.com/api/docs/guides/data-residency)
- [Amazon Bedrock availability by region](https://docs.aws.amazon.com/bedrock/latest/userguide/models-region-compatibility.html)
- [Claude Sonnet 5 on Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5.html)
- [Azure model availability by region](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability)
- [Azure OpenAI data processing in UAE North, Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/6085781/azure-openai-data-processing-in-uae-north)
- [Azure OpenAI in UAE North, Yatisphere](https://yatisphere.com/insights/azure-openai-uae-north-data-residency)
