# Security plan

The gateway holds the keys to every AI provider and sees every prompt, so it is a valuable target. This plan lists what we protect, how it could be attacked and what stops each attack.

## What we protect, most valuable first

1. Provider secrets and encryption keys
2. Prompts and replies
3. API keys, passwords and sessions
4. The separation between customers
5. Budgets, because stolen access costs real money
6. The audit log, because it proves what happened

## Who might attack

| Attacker | Example |
| --- | --- |
| Stranger on the internet | Guesses passwords or tries stolen API keys |
| Customer | Tries to see another customer's data |
| Employee of a customer | Uses more than allowed, or reads prompts of others |
| Our own administrator, or someone using that account | Changes settings or hides traces |
| Someone inside our supply chain | Puts harmful code in a library we use |
| Text inside a prompt or document | Tries to make the model break its rules |

## Attacks and protections

### Access

| Attack | Protection |
| --- | --- |
| Password guessing | Slow password checks, limits, short lockout, second factor for administrators |
| Finding out who has an account | The same answer whether an account exists or not |
| Stolen session | Short sessions, single-use renewal, device list, sign out everywhere |
| Stolen API key | Expiry date, allowed addresses, model list, budget, instant stop |
| Key published by accident | A recognizable start, so scanners can find it; revoke in one step |
| Accounts joined by a matching email | Never joined automatically |
| Former employee | Suspending a person ends sessions and blocks keys at once |
| Fake Microsoft tenant | Only approved tenants are accepted |

### Data

| Attack | Protection |
| --- | --- |
| One customer reads another's data | Checked in the application and again by the database itself |
| Break-in through the Gateway | The Gateway has no database login |
| Database copy is stolen | Prompts are encrypted, secrets are in the vault, keys and passwords are only fingerprints |
| Data leaves the region | List of allowed addresses, blocked outgoing network, database refuses models outside the region |
| A provider address is used to reach an internal system or the cloud machine's own keys | Addresses inside a private network are refused unless the account is marked as a server of our own and the region file names that server in `own_server_hosts`; the cloud machine's key service always is. Changing an account's address takes its secrets away, so a saved key is never sent to a new address. A key never travels without TLS. Just before each call the name is looked up, every address it leads to is checked, and the call goes to exactly that address. Redirects are never followed |
| A provider secret is read back or leaks | It goes straight to the vault and is never returned, logged or put in the audit log, only its last four characters. A test searches replies, logs, the database and the audit log for one |
| Prompts appear in technical logs | Logs never contain prompts, replies, keys or full requests |
| Curious administrator reads prompts | Separate role with an end date, a reason each time, and a log entry |

### Money and service

| Attack | Protection |
| --- | --- |
| Running up a huge bill | Cost is reserved before each call; budgets for key, person, team and project |
| Flooding with calls | Limits for each key and a limit on size; network protection in front |
| Agent that repeats itself | Budgets and limits now; run limits in release 2 |
| Same request sent again and again | Idempotency key |

### Changes and people

| Attack | Protection |
| --- | --- |
| One administrator makes a harmful change | Second factor for sensitive actions; second person for prices, restores and lifting security stops |
| Changing or deleting traces | Audit log cannot be edited; its latest fingerprint is copied to separate storage every hour |
| Fake settings sent to the Gateway | Every version is signed, and the Gateway checks it |
| Forged request from another website | Changes are accepted only from the admin website's own address |

### Our own code

| Attack | Protection |
| --- | --- |
| Harmful library | Few libraries, exact versions, automatic warnings, waiting a few days before new versions |
| Secret saved in the public repository | Automatic scan that blocks it |
| Release changed on the way | Built only by the automatic pipeline, signed, and checked before it runs |
| Known weakness in a server image | Scan on every release and every week |

### Attacks through text

| Attack | Protection |
| --- | --- |
| Hidden instructions in a document or prompt | Guardrails in release 2; until then the gateway passes text on and gives models no tools of its own |
| Model reply contains harmful web code | The website always shows replies as plain text or safe formatting |
| Personal data or secrets in prompts | Detection in release 2; until then prompt saving is off by default |

## Encryption

- **On the way:** every connection is encrypted, also between our own services.
- **At rest:** databases, disks, queue and backups are encrypted.
- **Prompts and replies:** encrypted a second time with a key for each organization. That key is itself locked by a master key in the vault.
- **Leaving customers:** deleting their key makes every remaining copy unreadable, also in backups.
- **Key changes:** master keys every year, provider secrets every 90 days, and at once after any suspicion.

## Who may enter the servers

- No standing access. Entry is requested, approved, limited in time and recorded.
- Real data is never copied to a test system.
- The two emergency accounts are kept offline and tested every three months.

## When something happens

| Step | Goal |
| --- | --- |
| Notice | Alerts for unusual spending, sign-ins, exports, blocked outgoing calls and changes in the audit log |
| Stop | Emergency stop, revoke keys, end sessions |
| Understand | Audit log and request records show who, what and when |
| Tell | Customers and authorities are informed as local law requires. Deadlines differ by region and need a legal adviser |
| Learn | A written review with changes, without blame |

Four situations are practised before launch: a leaked provider secret, a leaked API key, a stolen administrator account and one customer seeing another's data.

## Reporting a weakness

The repository is public, so people need a private way to report problems. Switch on GitHub's private vulnerability reporting before the first code is published.

## Known gaps in release 1

- No detection of personal data, secrets or hidden instructions in prompts (release 2)
- No passkeys and no automatic removal of leavers (release 2)
- No customer-managed encryption keys (release 3)

## Must be true before launch

- [ ] Every protection above for release 1 is built and tested
- [ ] An outside expert has tested the product, and serious findings are fixed
- [ ] A backup has been restored successfully
- [ ] The four practice situations have been completed
- [ ] A legal adviser has checked the first region
