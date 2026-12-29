# Security

## Reporting a weakness

Please report it privately, never in a public issue:
[report a weakness](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/security/advisories/new) on GitHub.

Say what you found, how to repeat it, and what it could lead to. Do not include real secrets or real
customer data. We aim to answer within 7 days, and tell you when it is fixed. We are glad to name you in the
release notes, if you wish.

## What is covered

The code in this repository: the Gateway, Control, the admin website, the database design and the files
that start them. A copy run by someone else is their own responsibility, but tell us if the weakness is
in our code.

## Versions

The product is not released yet. Fixes go into the newest version only.

## How we protect the code

- Every change runs a secret scan, a scan of libraries and a scan of the container images.
- Libraries have exact versions, and a new version is taken only after it has been out for a week.
- Outside GitHub Actions are pinned to an exact commit.

More is in the [security plan](docs/security-plan.md).
