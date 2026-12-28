# Decisions

What has been decided, and what is still open. All decisions below are from December 28, 2026.

## Decided

| Topic | Decision | Details |
| --- | --- | --- |
| Name | LLM Gateway, for now | A final name can come later |
| License | MIT: anyone may use, change, share and sell it, free of charge | [License](../LICENSE) |
| Regions | A full, separate copy in each region, UAE first | [Regions](architecture/regions.md) |
| Services | Two at launch: Gateway and Control | [Backend architecture](architecture/backend-architecture.md) |
| Languages for code | Python for services, TypeScript for the admin website | [Tech stack](architecture/tech-stack.md) |
| Website components | shadcn/ui | [Tech stack](architecture/tech-stack.md#main-libraries) |
| Website charts | Recharts | [Tech stack](architecture/tech-stack.md#main-libraries) |
| Playground | Compares two models side by side from the first release | [Screens](screens.md#playground) |
| Website style | Quiet and clear, in the direction of Stripe and Vercel | [Screens](screens.md#look) |
| Providers | Many, not only OpenAI, including models we host ourselves | [Providers](architecture/providers.md) |
| Teams | A team has its own budget, limits and reports | [Identity and access](identity-and-access.md#teams) |
| Arabic | English first, with everything needed to add Arabic built in from the start | [Languages](architecture/languages.md) |
| Keeping usage records | 24 months for now | [Database](architecture/database.md) |
| Deployment | Planned separately by the project owner | |
| Building | Design documents only, until the project owner says to start building | |
| Ideas for later | 14 ideas recorded, none approved yet | [Feature enhancements](feature-enhancements.md) |

## Assumed until confirmed

| Topic | Assumption |
| --- | --- |
| Who creates an organization | Only the platform owner; everyone else joins by invitation or company sign-in |
| Cloud for the UAE | Azure |
| Limits and budgets cannot be checked, because the fast store is down | Calls continue for 60 seconds, then are refused |
| A caller sets no output limit | The project's standard limit of 8,000 tokens applies |
| Time limits named in the designs | Invitations work for 7 days and password links for 30 minutes |
| Yearly access check | People nobody has confirmed by the end date are suspended |
| New models | Start as a preview for chosen projects |
| Details of the admin website, such as fonts and colors | As drawn in [Screens](screens.md) |

## Still open

| Topic | Needed before |
| --- | --- |
| Web address | Company sign-in and emails can work outside a test computer |
| Who sends our emails, from inside the region | The first real users sign up |
| How long to keep the audit log | The end of the first year of use |
| Legal check for each region | The first real customer data |

## Design documents

All planned design documents are written, and the pages of the first release are drawn, see [Screens](screens.md). Pages of later releases are drawn when the first release is in use.
