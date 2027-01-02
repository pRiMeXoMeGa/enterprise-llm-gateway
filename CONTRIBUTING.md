# Contributing

Thank you for helping. This page says how to start the product, run the checks and send a change.

## What you need

- Docker with Compose 2.24 or later
- For working on the code: [uv](https://docs.astral.sh/uv/) 0.14.0, and Node.js 24 with pnpm 12.30.1

You need no outside account. Passwords are created at random on the first start.

## Start and stop

```bash
docker compose up --build --wait   # start everything; done when every service is ready
docker compose down                # stop, and keep the data
docker compose down --volumes      # stop, and delete the data and the secrets
```

| Address | What |
| --- | --- |
| <http://localhost:8080> | Admin website |
| <http://localhost:8000> | Gateway, for applications |
| <http://localhost:8025> | Local mailbox: every mail the product sends |

All are open only to your own computer. To change a setting, copy `.env.example` to `.env`.

### The region

Each copy serves one region, set by `REGION` (`uae` to start). Its settings file in
`packages/shared/src/llm_shared/regions` lists the time zone, currency, language, approved locations and the
addresses of providers that process requests there. Every part checks its addresses against that file when it
starts, and stops if one does not belong to the region. Names inside the copy's own network, such as
`postgres` or `localhost`, are always allowed.

A real deployment uses its own copy of the file, named by `REGION_FILE`, with its own web address and the exact
addresses of its database, fast store and mail server in `service_hosts`. Cloud addresses rarely show their
region, so the file lists each one by name.

On its first start Control writes the region into the database. A later start with another region, time zone,
currency or `PUBLIC_URL` is refused: a copy never moves to another region.

## Trying it without any account

Three built-in stand-ins replace outside services, so nothing outside this computer is needed:

| Stand-in | Replaced later by |
| --- | --- |
| Test model: made-up answers in OpenAI's formats | A real provider account, in the admin website |
| Local mailbox | Any mail service, with `MAIL_SERVICE=smtp` |
| Local secret store: an encrypted file | Azure Key Vault, with `SECRET_STORE=azure_key_vault` (see below) |

The test model is reached through the Gateway, like any provider. In the website, let a project use one of its
models, give that model a price, and make a key for the project. Then ask it, normally or streamed:

```bash
curl http://localhost:8000/v1/chat/completions -H "Authorization: Bearer $GATEWAY_KEY" -H "Content-Type: application/json" -d '{"model": "test-small", "messages": [{"role": "user", "content": "Hello"}], "stream": true}'
```

The models `test-slow`, `test-busy`, `test-broken`, `test-cut-off` and `test-withdrawn` fail on purpose. So does
any model when a message contains `[test:busy]` or one of the others.

To fill a new, empty copy with the made-up companies, people and requests from the designs:

```bash
docker compose run --rm example-data
```

It runs only once. Nobody in the example data has a password.

### Connecting a provider

In the admin website, open **Models**, then **Provider accounts**, then **Add an account**. The test model is
already reachable at `http://test-model:8010/v1` and needs no secret. For OpenAI, use the address the region file
lists, such as `https://ae.api.openai.com/v1` in the UAE, and a key from an OpenAI project. An address the region
does not list is saved, but switched off. The secret goes straight into the secret store and is never shown again:
only its last four characters.

A model server of your own, such as Ollama, must first be named in `own_server_hosts` in the region file, for
example `own_server_hosts = ["test-model", "ollama"]`. Only accounts marked as our own server may use those names,
and no other name inside the network, so nobody can point the product at its database. Calls go over https; only a
server of our own that needs no key may be reached with plain `http://`, and a key is never sent that way.

Changing an account's address takes its saved secrets away, so a key is never sent somewhere its owner did not
choose. Type the secret again for the new address.

### Keeping secrets in Azure Key Vault

1. Create a key vault in the region, with Azure role-based access.
2. Give Control's managed identity the role *Key Vault Secrets Officer* on it, and the Gateway's the role
   *Key Vault Secrets User*, which can only read.
3. Add the vault's name, such as `made-up-vault.vault.azure.net`, to `service_hosts` in the region file.
4. Set `SECRET_STORE=azure_key_vault` and `AZURE_KEY_VAULT_URL=https://made-up-vault.vault.azure.net`, and
   `AZURE_CLIENT_ID` if the machine has more than one managed identity.

Only the machine's managed identity signs in, so no password for the vault exists, and no sign-in call leaves the
machine's own cloud.

Choose the store before the first start. The keys that protect authenticator apps and prove company domains are made
in the store on first use. A copy already in use that switches stores loses them: people would have to add their
authenticator app again. A tool that moves everything over is not built yet.

### Setting up a new region

A new copy has no accounts and no default password. Its first platform owner comes from a link that works once,
for one hour:

```bash
docker compose exec control python -m llm_control.setup_link
```

The setup pages come in step 1.12. Until then, the link's `token` (after `#`) works with the API: `POST /api/v1/setup/open`, then
`POST /api/v1/setup/owner` with a name, email and password. The owner then adds an authenticator app
(`POST /api/v1/me/second-factors`, then `.../{id}/confirm` with its first code) and names an emergency account
(`POST /api/v1/setup/emergency-account`), whose link to choose a password is in the local mailbox.

### Creating an account

The sign-in pages come in step 1.12. Until then, an account can be made through the API. Every change must
name the website's own address as its `Origin`, the way a browser does, or it is refused:

```bash
site=http://localhost:8080
curl $site/api/v1/auth/sign-up -H "Origin: $site" -H "Content-Type: application/json"   -d '{"email": "sara@northwind.example", "password": "quiet-mountain-lakes-at-dawn", "display_name": "Sara"}'
```

The confirmation mail is in the local mailbox at <http://localhost:8025>. Its link holds a `token` after `#`:

```bash
curl $site/api/v1/auth/verify-email -H "Origin: $site" -H "Content-Type: application/json" -d '{"token": "..."}'
curl -c cookies.txt $site/api/v1/auth/sign-in -H "Origin: $site" -H "Content-Type: application/json"   -d '{"email": "sara@northwind.example", "password": "quiet-mountain-lakes-at-dawn"}'
```

Signed in, the cookies give access for 10 minutes, and renewal gives 10 more:

```bash
curl -b cookies.txt $site/api/v1/me                    # my profile and organizations
curl -b cookies.txt $site/api/v1/me/sessions           # my devices
curl -b cookies.txt -c cookies.txt -X POST $site/api/v1/auth/refresh -H "Origin: $site"
curl -b cookies.txt -X DELETE $site/api/v1/me/sessions -H "Origin: $site"   # sign out on every device
```

A password needs at least 15 characters, and a few unusual words in a row are easy to remember. Leaked passwords
are refused. A new account belongs to no organization and can use nothing until someone invites it.

### A real mail service

Set `MAIL_SERVICE=smtp` and the `SMTP_` lines in `.env`. If the service needs a password, keep it in a file
and hand it over in a file named `compose.override.yaml`, which Compose reads by itself and git ignores:

```yaml
services:
  control:
    environment: { SMTP_PASSWORD_FILE: /run/secrets/smtp_password }
    secrets: [smtp_password]
secrets:
  smtp_password: { file: ./smtp_password.txt }
```

### A bigger list of leaked passwords

The product already refuses 46,483 of the most used passwords. To refuse more, put your own list in a file, one
password per line, and hand it over in `compose.override.yaml`. Control refuses to start if the file is missing.

```yaml
services:
  control:
    environment: { LEAKED_PASSWORDS_FILE: /run/leaked/passwords.txt }
    volumes: ["./leaked-passwords.txt:/run/leaked/passwords.txt:ro"]
```

### Microsoft company sign-in

Microsoft sign-in is off until you set it up, so a fresh copy needs no Microsoft account. One application in
Microsoft Entra serves the whole region. Each organization then approves its own company's Microsoft tenant.
Only who a person is goes to Microsoft and back: never a prompt, an answer or usage.

Microsoft has one worldwide sign-in address, `login.microsoftonline.com`, and none inside a region. A region may
call it only if its region file lists it in `sign_in_hosts`. The UAE file does. The other regions do not yet,
because the project owner has not approved it there.

**1. Register the application** (once for the region, by whoever runs it):

1. In the [Microsoft Entra admin center](https://entra.microsoft.com), open *App registrations* and choose
   *New registration*.
2. Name it, for example *LLM Gateway (UAE)*. Under *Supported account types*, choose accounts in any
   organizational directory, so that every customer's company can sign in.
3. Under *Redirect URI*, choose *Web* and enter your address followed by `/api/v1/auth/microsoft/callback`, for
   example `https://uae.example.com/api/v1/auth/microsoft/callback`.
4. Under *Certificates & secrets*, make a new client secret. Copy its value into a file such as
   `microsoft_secret.txt` at the top of the repository, which git ignores, and never put it anywhere else.
5. Under *Token configuration*, add the optional claims `email` and `amr` to the ID token. With `amr`, Microsoft
   says when a person used a second step, and then the product does not ask for its own code as well. Without
   it, administrators also enter a code from an authenticator app here. Microsoft explains optional claims on
   [this page](https://learn.microsoft.com/entra/identity-platform/optional-claims-reference).
6. To give roles from Microsoft, add *App roles*, for example `Gateway.Admins` and `Gateway.Analysts`.

**2. Hand it to Control.** Put the application's ID in `.env` as `MICROSOFT_CLIENT_ID`, and the secret in
`compose.override.yaml`:

```yaml
services:
  control:
    environment: { MICROSOFT_CLIENT_SECRET_FILE: /run/secrets/microsoft_secret }
    secrets: [microsoft_secret]
secrets:
  microsoft_secret: { file: ./microsoft_secret.txt }
```

Control refuses to start if the secret is missing or if the sign-in address is not on the region's list.

**3. Each organization approves its company** (by one of its administrators, with permission `sign_in.manage`):

1. An administrator of the company's own Microsoft tenant consents to the application for the company, and gives
   people its app roles under *Enterprise applications*.
2. In this product, the organization approves the tenant by signing in from it: `createMicrosoftTenant` gives a
   Microsoft address, and its administrator signs in there with a work account of the company. The tenant is the
   one Microsoft signed them in from, so nobody can type in another company's tenant ID. It may choose that
   people are created at their first sign-in, or that only people who linked Microsoft to their account can come in.
3. It links Microsoft app roles to roles of this product (`replaceMicrosoftRoles`). At every sign-in, those roles
   follow the person's app roles: added, and removed once Microsoft no longer gives them.
4. It adds its email domain (`createDomain`), publishes the TXT record that the answer shows at its domain
   provider, and checks it (`verifyDomain`). Several organizations may add a domain, but only one can prove it:
   the first to prove it keeps it, and the others' claims are removed. With `require_microsoft`, addresses at a proved domain can then
   sign in only with Microsoft. Platform owners keep their password, so the region can always be reached.

People are known by their tenant and object ID, never by email, so the same address in two tenants is two people.

## Checks

```bash
uv sync --locked --all-groups               # install the Python tools
uv run ruff format --check . && uv run ruff check . && uv run mypy

eval "$(sh infrastructure/ci/start-test-services.sh)"   # a throwaway database, Valkey and mailbox
REQUIRE_SERVICES=1 uv run pytest            # all Python tests
uv run pytest services/gateway/tests/test_gateway.py::test_the_gateway_has_no_database_settings   # one test
sh infrastructure/ci/design-checks.sh       # database rules, API files and providers

cd web/admin && pnpm install --frozen-lockfile
pnpm run check && pnpm run build && pnpm run test && pnpm run e2e
```

Without the test database, the tests that need it are skipped. GitHub Actions always runs them.

## Database changes

Change the database only through a new file in `database/migrations/versions`. Never edit one that was
released. Change `database/schema.sql` in the same way: a test checks that both build the same database.
After a change, rebuild the Control API file with `api/tools/build_control_api.py`, as
[API](docs/architecture/api.md#run-the-tests) explains.

## Reaching the database

Code reaches the database only through `services/control/src/llm_control/database.py`. A test fails if
anything else opens a connection, apart from the migration step and the example data.

```python
with db.read(organization_id, actor) as tx:  # read only
    rows = tx.rows("select id, name from tenancy.projects")
with db.change(organization_id, actor) as tx:  # saved only together with its audit entry
    tx.execute("update tenancy.projects set name = %s where id = %s", [name, project_id])
    tx.audit("project.change", "project", project_id, before=old, after=new)
```

- Each transaction is for one organization. Row-level security then shows only that organization's rows.
- Work across the whole region must be named in `REGION_WIDE`, together with the logins allowed to do it.
- A change without an audit entry is undone. A failed audit entry undoes the change.
- The connections are normal ones, used from threads, because psycopg's async mode does not work on Windows.
  Endpoints that use the database are plain `def` functions, which FastAPI runs in threads.

## Rules

The rules in [CLAUDE.md](CLAUDE.md) apply to everyone. The most important ones:

- Customers stay separate, and data stays in its region.
- No secrets or prompts in code, logs, tests, pictures or commits. This repository is public.
- Tests first. Never switch off or weaken a check to get a green result.
- Few libraries, with exact versions that have been out for at least a week.
- Names of people and companies in examples are made up.

## Sending a change

Make a branch, and open a pull request into `dev`. Every check must pass. Say what you changed, how you
tested it, and what is still open.

To report a weakness, do not open a public issue. See [SECURITY.md](SECURITY.md).
