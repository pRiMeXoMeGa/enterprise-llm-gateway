# Step 1.09: Customers, their people, their roles and invitations

**Finished:** December 30, 2026 · **Pull request:** [#10](https://github.com/pRiMeXoMeGa/enterprise-llm-gateway/pull/10) · **Plan:** [release 1, step 1.09](../build-plan/release-1.md#109-organizations-roles-people-and-invitations)

## In one sentence

The person who runs a region can now add a customer company, and each company can invite its own people, give them roles, and remove them again, without ever seeing another company.

## Why this step was needed

Until now, the product knew who a person was, but not which company they worked for or what they were allowed to do. The tests had to write companies straight into the database.

A company that uses the product needs four things:

- someone to set it up for them (the platform owner);
- a way to bring in its staff (invitations);
- a way to say who may do what (roles);
- a way to shut someone out quickly (suspending or removing).

And above all, two companies side by side must never notice each other.

## What we built

### One lock for every door

- **Every action on a company, or on the region, passes the same check.** The check reads from the API file which permission the action needs, and whether it asks for a fresh code from the authenticator app.
- **No action can choose its own permission.** If someone adds an action without the check, or one that is not in the API file, the product refuses to start.
- **Someone outside a company sees nothing.** Asking about a company you do not belong to gives "nothing was found", the same answer as for a company that does not exist. So nobody can find out which companies are there.

### Companies (for the platform owner)

- **Create a company** with a name, a short name for addresses, its first monthly budget, the models it may use, and the email address of its first administrator. All of this is saved together: all of it, or nothing.
- **This waits for the first setup.** A company can be created only once the region has a platform owner with a second step and an emergency account.
- **The first administrator gets an invitation by email.** It works for 7 days, and only for that address.
- **Suspend a company.** At once, its people can no longer open it, and nobody signs in through its Microsoft account. Their own accounts stay.
- **Totals for each company:** how many people, how many requests, and the cost. Never a single request, a prompt or an answer.
- **Approved locations:** the places where AI models may process requests for this region. Only places listed in the region file can be added, and their description comes from that file.

### The company's own settings

- Name, time zone, language, currency for showing amounts, how long usage is kept, and whether people need a second step. A change needs the "version" the person last saw, so two administrators never overwrite each other without noticing.

### People

- **List and search** people by name or email, by status, or by how long they have been away.
- **Approve, suspend and restore** a person. Suspending signs them out at once.
- **Remove** a person. Their roles here end, but they keep their own account, so they can be invited again later.
- **Sign a person out everywhere**, for example after a lost laptop.
- **A company always keeps one administrator.** The last one cannot be removed, suspended, or lose the role. Someone else must get it first.

### Roles

- The ten roles from the plan, each with its own list of permissions. The full table is in [Identity and access](../identity-and-access.md#what-each-role-may-do).
- **Nobody can give a role with more rights than their own.** So nobody can make themselves more powerful by giving themselves a bigger role.
- **Project admins and developers get their role for one project.**
- A role can have an end date, after which it stops working.

### Prompt reading

- Reading people's saved prompts and answers is the most private right in the product. It belongs only to the Prompt reader role, and no other role has it.
- **Only an organization admin can give it, and never to themselves.** They must write down why, and it must end within 30 days. The reason is saved in the change log. It can never be given by invitation.

### Invitations

- **Invite several people at once**, with a role, and if needed a project and a team.
- Each person gets an email with a link. **The link works for 7 days, once, and only for the invited address.**
- Someone signed in with another address cannot use it, even if the link reaches them.
- **Someone new can sign up from the link.** As soon as they confirm their email address, they join the company.
- A new invitation for the same address replaces the old one. An invitation can also be withdrawn.

### Microsoft accounts and invitations

- Microsoft does not check every email address it sends. So for a Microsoft account, an invitation counts only when the company **approved that Microsoft account's company** and **proved it owns the address's domain**.
- Then the invitation also works at the person's very first Microsoft sign-in, even if the company chose not to let everyone from Microsoft in.

## Keeping customers apart

- Every action on a company was tried by the administrator of another company. Every try got "nothing was found", and nothing changed.
- **A new test makes sure this stays true.** If someone later adds an action on a company without saying what the other company tries, the test fails on GitHub.

## How we know it works

- **New tests** for every part above, including every role against every permission, compared with the table in the documents.
- **New database checks:** the platform owner may add only the first invitation, the sign-in part may add a person to a team but never remove one, and only a link that confirms an address can carry an invitation.

## What the independent check found

Before this step went in, a separate reviewer went through it as if someone else had built it, and tried to break it. It found eleven problems. A new test was written for each real one, it failed first, and then the problem was fixed:

- **Inviting did not ask for a fresh code**, while giving a role did. Someone with a stolen session could have invited their own address as an administrator. Now inviting asks too.
- **A Microsoft role link could give Finance admin**, getting round "nobody gives more than they have". Now links follow the same rule.
- **A platform owner could give Prompt reader in any company.** Now only an administrator of that company can, as the owner decided.
- **The last administrator could leave if someone else had the role "until tomorrow".** Now only an administrator role without an end date keeps a company going. Microsoft can't take away the last one either.
- **A role that ran out could not be given again**, and an invitation for it did nothing. Now the old one makes way.
- **The invitation email's subject said "{organization}"** instead of the name. Fixed.
- **The platform owner's totals had no budget.** Now they do.
- **A replaced invitation left no entry of its own in the change log.** Now it does.
- **The API file said an address may not appear twice**, while the code quietly counted it once. The file now says what the code does.

Two were notes, not faults. A comment about who chooses a company's name was corrected. And there is no way yet to bring back a suspended company: that is a question for the owner.

## Choices the owner made

- **Prompt reader:** an organization admin may give it to someone else, with a reason, for at most 30 days.
- **Microsoft accounts:** an invitation counts when the company vouches for the address, as described above.

## What the rules lead to

- **Only a platform owner can make someone a Finance admin.** A finance admin may change prices, which an organization admin may not, so by the rule "nobody gives more than they have" an organization admin cannot give it. The owner may want to change this. It is one rule.

## Left for later steps

- **1.10** adds projects and teams, so project roles and team places can be used for real.
- **1.12 and 1.13** build the pages: the invitation page, the people page and the company settings.
- **1.17** makes suspending a company also stop its AI calls, once the Gateway reads published settings.
- **1.18** blocks the keys of a suspended person, once keys exist.

## Where to find it

- The one check: `services/control/src/llm_control/operations.py`
- Companies and locations: `organizations.py`; people, roles and invitations: `people.py` and `invitations.py`; the addresses: `organizations_api.py`
- The database change: `database/migrations/versions/0005_organizations.py`
- The tests: `services/control/tests/test_organizations.py`, and the Microsoft invitations in `test_microsoft.py`
