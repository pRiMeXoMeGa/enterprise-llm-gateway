import { execFileSync } from "node:child_process";
import { type APIRequestContext, type Browser, expect, type Page, test } from "@playwright/test";
import OpenAI from "openai";
import { codeFor } from "../e2e/totp";
import en from "../src/locales/en.json" with { type: "json" };

// Done when (1.12): a person goes from an empty copy to a signed-in platform owner, using only the website.
// Done when (1.13): that owner sets up a customer completely, without touching the server: an organization, its
// first administrator, a project, a team, an invited person, a changed role, and that change in the audit log.
// Done when (1.15): a new model of the test provider is found, tested, priced and allowed for one project.
// Done when (1.19): the first real answer travels through the whole product, with its exact cost.
// SETUP_LINK is printed by `docker compose exec control python -m llm_control.setup_link`.
declare const process: { env: Record<string, string | undefined> }; // Node's, without its type package
const SETUP_LINK = process.env.SETUP_LINK ?? "";
const OWNER = { name: "Dana Fictional", email: "made-up-owner@northwind.example" };
const PASSWORD = `made-up ${crypto.randomUUID()}`; // never the same twice, and never kept
const CUSTOMER = "Northwind Trading";
const ADMIN = { name: "Mona Example", email: "made-up-admin@northwind.example" };
const DEVELOPER = { name: "Omar Sample", email: "made-up-developer@northwind.example" };
const FINANCE = { name: "Lina Madeup", email: "made-up-finance@northwind.example" };
const MAILBOX = "http://127.0.0.1:8025/api/v1";
const field = (page: Page, label: string) => page.getByLabel(label, { exact: true });

/** The link in the newest mail to this address, from the local mailbox. */
async function linkIn(request: APIRequestContext, to: string, path: string): Promise<string> {
  const search = `${MAILBOX}/search?query=${encodeURIComponent(`to:"${to}"`)}`;
  let id = "";
  await expect
    .poll(async () => {
      const found = (await (await request.get(search)).json()) as { messages: { ID: string }[] };
      id = found.messages[0]?.ID ?? "";
      return id;
    })
    .not.toBe("");
  const mail = (await (await request.get(`${MAILBOX}/message/${id}`)).json()) as { Text: string };
  const link = mail.Text.match(new RegExp(`https?://\\S+${path}#token=[\\w.-]+`))?.[0];
  expect(link, `a ${path} link in the mail to ${to}`).toBeTruthy();
  await request.delete(`${MAILBOX}/messages`, { data: { IDs: [id] } });
  return (link ?? "").replace(/^https?:\/\/[^/]+/, "");
}

/** A new person follows an invitation: creates an account with its address and confirms it by email. */
async function joinByInvitation(browser: Browser, request: APIRequestContext, name: string, email: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto(await linkIn(request, email, "/invitation"));
  await page.getByRole("link", { name: en.invitation.signUp }).click();
  await expect(page.getByText(en.signUp.withInvitation)).toBeVisible();
  await field(page, en.common.name).fill(name);
  await field(page, en.common.email).fill(email);
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signUp.submit }).click();
  await expect(page.getByRole("heading", { name: en.signUp.sentTitle })).toBeVisible();
  await page.goto(await linkIn(request, email, "/verify-email"));
  await expect(page.getByRole("heading", { name: en.verifyEmail.doneTitle })).toBeVisible();
  return { context, page };
}

/** A first sign-in to a customer: every customer asks for an app, so one is added. Gives the app's address and
 * the code used. */
async function signInAndAddApp(page: Page, email: string): Promise<{ app: string; used: string }> {
  await field(page, en.common.email).fill(email);
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signIn.submit }).click();
  await expect(page.getByRole("heading", { name: en.protect.title })).toBeVisible();
  const app = (await page.getByRole("link", { name: en.setup.code.openApp }).getAttribute("href")) ?? "";
  const used = await codeFor(app);
  await field(page, en.setup.code.code).fill(used);
  await page.getByRole("button", { name: en.common.continue }).click();
  await page.getByRole("button", { name: en.setup.recovery.kept }).click();
  return { app, used };
}

/** Runs a change; if the product asks to confirm with a fresh code first, gives one. */
async function withCode(
  page: Page,
  address: string,
  used: string,
  act: () => Promise<void>,
): Promise<string> {
  await act();
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  if (await confirm.isVisible({ timeout: 3000 }).catch(() => false)) {
    used = await freshCode(address, used);
    await confirm.getByLabel(en.secondStep.code).fill(used);
    await confirm.getByRole("button", { name: en.common.continue }).click();
  }
  return used;
}

/** A code from a later 30-second window than `used`: the product accepts each code only once. */
async function freshCode(address: string, used: string): Promise<string> {
  for (;;) {
    const code = await codeFor(address);
    if (code !== used) return code;
    await new Promise((r) => setTimeout(r, 1000));
  }
}

test("an empty copy gets its first platform owner, who sets up a customer, through the website", async ({
  browser,
  page,
  request,
}) => {
  test.setTimeout(480_000); // several people sign in, and each code is used once, so some wait for the next one
  expect(SETUP_LINK, "SETUP_LINK must hold the link from llm_control.setup_link").toMatch(/\/setup#token=/);
  // The product's own page security policy must never block the product itself: fonts, scripts or styles.
  const blocked: string[] = [];
  await page.exposeFunction("reportBlocked", (what: string) => blocked.push(what));
  await page.addInitScript(() =>
    document.addEventListener("securitypolicyviolation", (e) => {
      (window as unknown as { reportBlocked: (what: string) => void }).reportBlocked(
        `${e.effectiveDirective} ${e.blockedURI.slice(0, 40)}`,
      );
    }),
  );
  await page.goto(SETUP_LINK.replace(/^https?:\/\/[^/]+/, ""));
  await expect(
    page.getByRole("heading", { name: en.setup.account.title.replace("{{region}}", en.regions.uae) }),
  ).toBeVisible();
  await field(page, en.common.name).fill(OWNER.name);
  await field(page, en.common.email).fill(OWNER.email);
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.setup.account.submit }).click();

  await expect(page.getByRole("heading", { name: en.setup.code.title })).toBeVisible();
  const address = (await page.getByRole("link", { name: en.setup.code.openApp }).getAttribute("href")) ?? "";
  let used = await codeFor(address);
  await field(page, en.setup.code.code).fill(used);
  await page.getByRole("button", { name: en.common.continue }).click();
  await expect(page.getByRole("heading", { name: en.setup.recovery.title })).toBeVisible();
  await page.getByRole("button", { name: en.setup.recovery.kept }).click();

  await field(page, en.setup.emergency.displayName).fill("Sam Madeup");
  await field(page, en.setup.emergency.email).fill("made-up-helper@northwind.example");
  await page.getByRole("button", { name: en.setup.emergency.submit }).click();
  const done = page.getByRole("heading", { name: en.setup.emergency.sentTitle });
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await expect(done.or(confirm)).toBeVisible();
  if (await confirm.isVisible()) {
    used = await freshCode(address, used);
    await confirm.getByLabel(en.secondStep.code).fill(used);
    await confirm.getByRole("button", { name: en.common.continue }).click();
  }
  await expect(done).toBeVisible();
  // The mail goes out a moment later, through the local mailbox.
  const helperMail = `${MAILBOX}/search?query=${encodeURIComponent('to:"made-up-helper@northwind.example"')}`;
  await expect.poll(async () => (await (await request.get(helperMail)).json()).messages.length).toBe(1);

  await page.getByRole("button", { name: en.setup.emergency.start }).click();
  await expect(page).toHaveURL(/\/region$/);
  await expect(page.getByRole("heading", { name: `Hello, ${OWNER.name}` })).toBeVisible();
  await expect(page.getByText(en.home.finishSetup)).toHaveCount(0);

  // Sign out, and back in with the password and the app.
  await page.getByRole("button", { name: en.frame.account }).click();
  await page.getByRole("menuitem", { name: en.frame.signOut }).click();
  await expect(page).toHaveURL(/\/sign-in/);
  await field(page, en.common.email).fill(OWNER.email);
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signIn.submit }).click();
  await field(page, en.secondStep.code).fill(await freshCode(address, used));
  await page.getByRole("button", { name: en.common.continue }).click();
  await expect(page).toHaveURL(/\/region$/);
  await expect(page.getByRole("heading", { name: `Hello, ${OWNER.name}` })).toBeVisible();

  // A customer, set up through the website alone ------------------------------------------------------------
  await page.goto("/region/organizations");
  const form = page.getByRole("region", { name: en.organizations.new });
  await form.getByLabel(en.organizations.name, { exact: true }).fill(CUSTOMER);
  await form.getByLabel(en.organizations.firstAdmin, { exact: true }).fill(ADMIN.email);
  await form.getByLabel(en.organizations.budget, { exact: true }).fill("500.00");
  used = await withCode(page, address, used, () =>
    form.getByRole("button", { name: en.organizations.create }).click(),
  );
  await expect(form.getByRole("status")).toContainText(CUSTOMER);
  await expect(page.getByRole("cell", { name: CUSTOMER, exact: true })).toBeVisible();

  // The first administrator joins, adds an app, and builds the organization.
  const admin = (await joinByInvitation(browser, request, ADMIN.name, ADMIN.email)).page;
  await admin.getByRole("link", { name: en.verifyEmail.signIn }).click();
  const adminSignIn = await signInAndAddApp(admin, ADMIN.email);
  const adminApp = adminSignIn.app;
  let adminUsed = adminSignIn.used;
  await expect(admin.getByRole("heading", { name: `Hello, ${ADMIN.name}` })).toBeVisible();

  await admin.getByRole("link", { name: en.menu.projects }).first().click();
  await admin.getByRole("button", { name: en.projects.newProject }).click();
  const newProject = admin.getByRole("dialog", { name: en.projects.newProject });
  await newProject.getByLabel(en.common.name, { exact: true }).fill("Customer help");
  await newProject.getByRole("button", { name: en.projects.create }).click();
  await expect(admin.getByRole("link", { name: "Customer help" })).toBeVisible();
  await admin.getByRole("button", { name: en.projects.newTeam }).click();
  const newTeam = admin.getByRole("dialog", { name: en.projects.newTeam });
  await newTeam.getByLabel(en.common.name, { exact: true }).fill("Search team");
  await newTeam.getByLabel(en.projects.lead, { exact: true }).selectOption({ label: ADMIN.name });
  await newTeam.getByRole("button", { name: en.projects.createTeam }).click();
  await expect(admin.getByRole("link", { name: "Search team" })).toBeVisible();

  await admin.getByRole("link", { name: en.menu.people }).first().click();
  await admin.getByRole("button", { name: en.people.invite }).click();
  const invite = admin.getByRole("dialog", { name: en.people.inviteTitle });
  await invite.getByLabel(en.people.addresses, { exact: true }).fill(DEVELOPER.email);
  await invite.getByLabel(en.people.role, { exact: true }).selectOption("developer");
  await invite.getByLabel(en.people.project, { exact: true }).selectOption({ label: "Customer help" });
  await invite.getByLabel(en.people.team, { exact: true }).selectOption({ label: "Search team" });
  adminUsed = await withCode(admin, adminApp, adminUsed, () =>
    invite.getByRole("button", { name: en.people.send }).click(),
  );
  await expect(invite.getByRole("status")).toHaveText(en.people.invited_one);
  await invite.getByRole("button", { name: en.common.close }).first().click();
  // Someone from finance too. Only a platform owner may make them a finance admin, later on.
  await admin.getByRole("button", { name: en.people.invite }).click();
  await invite.getByLabel(en.people.addresses, { exact: true }).fill(FINANCE.email);
  await invite.getByLabel(en.people.role, { exact: true }).selectOption("analyst");
  adminUsed = await withCode(admin, adminApp, adminUsed, () =>
    invite.getByRole("button", { name: en.people.send }).click(),
  );
  await expect(invite.getByRole("status")).toHaveText(en.people.invited_one);
  await invite.getByRole("button", { name: en.common.close }).first().click();

  // The person invited joins by confirming their address; the administrator then changes their role.
  const developer = await joinByInvitation(browser, request, DEVELOPER.name, DEVELOPER.email);
  await developer.context.close();
  await admin.reload();
  await admin
    .getByRole("button", { name: new RegExp(DEVELOPER.name) })
    .first()
    .click();
  const panel = admin.getByRole("region", { name: DEVELOPER.name });
  await panel.getByRole("radio", { name: new RegExp(en.roles.analyst.name) }).check();
  adminUsed = await withCode(admin, adminApp, adminUsed, () =>
    panel.getByRole("button", { name: en.common.save, exact: true }).click(),
  );
  await expect(panel.getByRole("list", { name: en.people.currentRoles })).toHaveText(en.roles.analyst.name);

  await admin.getByRole("link", { name: en.menu.audit }).first().click();
  await admin.getByRole("button", { name: en.audit.actions.role_give }).first().click();
  const entry = admin.getByRole("region", { name: `${ADMIN.name}: ${en.audit.actions.role_give}` });
  await expect(entry).toContainText("analyst");

  // The test model is connected in the website, with no change to code, and answers its test call.
  await admin.getByRole("link", { name: en.menu.models }).first().click();
  await admin.getByRole("button", { name: en.models.addAccount }).click();
  const add = admin.getByRole("dialog", { name: en.models.addTitle });
  await add.getByRole("radio", { name: en.models.providers.testModel }).check();
  await add.getByLabel(en.common.name, { exact: true }).fill("Test model");
  adminUsed = await withCode(admin, adminApp, adminUsed, () =>
    add.getByRole("button", { name: en.models.testAndSave }).click(),
  );
  await expect(add).toBeHidden();
  await expect(admin.getByText(en.models.states.working).filter({ visible: true }).first()).toBeVisible();

  // A new model of the test provider is found: the catalog of this release does not know test-small.
  const c = en.models.catalog;
  await admin.getByRole("tab", { name: en.models.tabs.models }).click();
  await admin.getByRole("link", { name: c.addModel }).click();
  const offered = (name: string) => admin.getByRole("radio", { name: new RegExp(`^${name}`) });
  await expect(offered("test-small")).toHaveAccessibleName(new RegExp(c.found.new));
  await offered("test-small").check();
  await expect(admin.getByText(c.newText)).toBeVisible();

  // The platform owner adds it to the region's catalog, and lets this customer use it.
  const r = en.regionModels;
  await page.goto("/region/regionModels");
  const newModel = page.getByRole("heading", { name: r.add }).locator("..");
  await newModel.getByLabel(r.provider, { exact: true }).selectOption({ label: "Test model" });
  await newModel.getByLabel(r.name, { exact: true }).fill("test-small");
  await newModel.getByLabel(r.madeBy, { exact: true }).fill("Test model");
  await newModel.getByRole("button", { name: r.addButton }).click();
  await page.getByLabel(r.company, { exact: true }).selectOption({ label: CUSTOMER });
  await page.getByRole("checkbox", { name: "test-small" }).check();
  used = await withCode(page, address, used, () =>
    page.getByRole("button", { name: en.common.save }).click(),
  );
  await expect(page.getByRole("status")).toHaveText(r.saved);
  // What a new model can do is unknown, so the Gateway would refuse what it may not do, such as streaming. The
  // platform owner records it through the API, as the website has no page for it yet.
  const found = await page.request.get("/api/v1/models?search=test-small");
  const smallId = ((await found.json()) as { items: { id: string; name: string }[] }).items.find(
    (m) => m.name === "test-small",
  )?.id;
  const abilities = await page.request.post(`/api/v1/region/models/${smallId}/capabilities`, {
    headers: { Origin: "http://localhost:8080" },
    data: { supports_streaming: true },
  });
  expect(abilities.status()).toBe(201);

  // The administrator tests it, and lets one project try it first.
  await admin.reload();
  await expect(offered("test-small")).toHaveAccessibleName(new RegExp(c.found.ready));
  await offered("test-small").check();
  await admin.getByRole("button", { name: c.testNow }).click();
  await expect(admin.getByText(c.priceByFinance)).toBeVisible({ timeout: 60_000 });
  await admin.getByRole("checkbox", { name: "Customer help" }).check();
  await admin.getByRole("button", { name: c.addAsPreview }).click();
  await expect(admin.getByRole("status")).toHaveText(c.addedWaiting);

  // The platform owner makes two people of the customer finance admins: one proposes the price, one approves it.
  const finance = await joinByInvitation(browser, request, FINANCE.name, FINANCE.email);
  await page.goto("/region/organizations");
  const o = en.organizations;
  const financePanel = page.getByRole("region", { name: o.finance });
  await financePanel.getByLabel(o.company, { exact: true }).selectOption({ label: CUSTOMER });
  for (const person of [FINANCE, DEVELOPER]) {
    await financePanel.getByLabel(o.person, { exact: true }).selectOption({ label: person.name });
    used = await withCode(page, address, used, () =>
      financePanel.getByRole("button", { name: o.makeFinance }).click(),
    );
    await expect(financePanel.getByRole("status")).toHaveText(o.madeFinance.replace("{{name}}", person.name));
  }

  await finance.page.getByRole("link", { name: en.verifyEmail.signIn }).click();
  await signInAndAddApp(finance.page, FINANCE.email);
  await finance.page.getByRole("link", { name: en.menu.models }).first().click();
  await finance.page.getByRole("link", { name: "test-small" }).filter({ visible: true }).click();
  await field(finance.page, c.priceInput).fill("0.10");
  await field(finance.page, c.priceOutput).fill("0.40");
  await finance.page.getByRole("radio", { name: c.bases.internal_rate }).check();
  await field(finance.page, c.priceSource).fill("Our rate card");
  await finance.page.getByRole("button", { name: c.propose }).click();
  await expect(finance.page.getByText(c.ownProposal)).toBeVisible();
  await finance.context.close();

  const second = await browser.newContext();
  const approver = await second.newPage();
  await approver.goto("/sign-in");
  const approverSignIn = await signInAndAddApp(approver, DEVELOPER.email);
  await approver.getByRole("link", { name: en.menu.models }).first().click();
  await approver.getByRole("link", { name: "test-small" }).filter({ visible: true }).click();
  await withCode(approver, approverSignIn.app, approverSignIn.used, () =>
    approver.getByRole("button", { name: c.approve }).click(),
  );
  await expect(approver.getByText("$0.10 in, $0.40 out")).toBeVisible();
  await second.close();

  // Priced, the model can be switched on for the project chosen.
  await admin.getByRole("link", { name: en.menu.models }).first().click();
  await admin.getByRole("tab", { name: en.models.tabs.models }).click();
  await admin.getByRole("link", { name: "test-small" }).filter({ visible: true }).click();
  await admin.getByRole("radio", { name: new RegExp(c.stateChoices.preview.name) }).check();
  await admin.getByRole("button", { name: en.common.save }).click();
  await expect(admin.getByRole("button", { name: en.common.save })).toBeDisabled();
  await expect(admin.getByText("Customer help").filter({ visible: true }).first()).toBeVisible();
  await admin.getByRole("link", { name: c.allModels }).click();
  await admin.getByRole("tab", { name: en.models.tabs.models }).click();
  await expect(admin.getByText(c.states.preview).filter({ visible: true }).first()).toBeVisible();

  // The Prices tab shows the price in force, and the server works out a day exactly:
  // 5,000 requests of 1,200 tokens in and 300 out, at $0.10 and $0.40 per million, are $0.60 + $0.60.
  await admin.getByRole("tab", { name: en.models.tabs.prices }).click();
  const calculator = admin.getByRole("heading", { name: en.prices.calculator }).locator("..").locator("..");
  await expect(calculator.getByText("$1.20")).toBeVisible();

  // Step 1.17 is done when a change in the website reaches both Gateway copies within 5 seconds. The change is
  // made in the website; the copies are watched through Control, which hears from each copy what it uses.
  const org = /\/organizations\/([0-9a-f-]{36})/.exec(admin.url())?.[1];
  expect(org).toBeTruthy();
  const inUse = async () => {
    const [versions, copies] = await Promise.all(
      ["settings-releases?limit=1", "gateway-instances"].map(async (what) =>
        (await admin.request.get(`/api/v1/organizations/${org}/${what}`)).json(),
      ),
    );
    const newest = (versions as { items: { version: number }[] }).items[0]?.version;
    const used = (copies as { items: { instance_name: string; settings_version: number }[] }).items;
    return { newest, used: Object.fromEntries(used.map((c) => [c.instance_name, c.settings_version])) };
  };
  await expect
    .poll(async () => Object.keys((await inUse()).used).sort(), { timeout: 30_000 })
    .toEqual(["gateway-1", "gateway-2"]);
  const before = (await inUse()).newest ?? 0;
  await admin.getByRole("link", { name: en.menu.projects }).first().click();
  await admin.getByRole("button", { name: en.projects.newProject }).click();
  const another = admin.getByRole("dialog", { name: en.projects.newProject });
  await another.getByLabel(en.common.name, { exact: true }).fill("Invoices");
  const changed = Date.now();
  await another.getByRole("button", { name: en.projects.create }).click();
  await expect
    .poll(
      async () => {
        const now = await inUse();
        return (
          (now.newest ?? 0) > before &&
          now.used["gateway-1"] === now.newest &&
          now.used["gateway-2"] === now.newest
        );
      },
      { timeout: 5_000, intervals: [100] },
    )
    .toBe(true);
  expect(Date.now() - changed).toBeLessThan(5_000);
  // The settings page shows it too.
  const { newest } = await inUse();
  await admin.getByRole("link", { name: en.menu.settings }).first().click();
  const copiesShown = admin.getByRole("table", { name: en.settings.copies });
  for (const copy of ["gateway-1", "gateway-2"]) {
    await expect(copiesShown.getByRole("row").filter({ hasText: copy })).toContainText(
      en.settings.version.replace("{{version}}", String(newest)),
    );
  }

  // Step 1.18 is done when a key made in the website works with the official OpenAI library to list models.
  // The key is shown once; the library gets it only through the environment, and lists what the project may use.
  await admin.getByRole("link", { name: en.menu.keys }).first().click();
  await admin.getByRole("button", { name: en.keys.new }).click();
  const newKey = admin.getByRole("dialog", { name: en.keys.new });
  await newKey.getByLabel(en.keys.name, { exact: true }).fill("Help desk bot");
  await newKey.getByLabel(en.keys.project, { exact: true }).selectOption({ label: "Customer help" });
  adminUsed = await withCode(admin, adminApp, adminUsed, () =>
    newKey.getByRole("button", { name: en.keys.make }).click(),
  );
  const shownKey = admin.getByRole("dialog", { name: /Help desk bot/ });
  const apiKey = (await shownKey.locator("code").textContent()) ?? "";
  expect(apiKey).toMatch(/^gw_uae_/);
  await shownKey.getByRole("button", { name: en.keys.done }).click();
  const listModels = () => {
    try {
      return JSON.parse(
        execFileSync("uv", ["run", "--no-sync", "python", "infrastructure/ci/list-models.py"], {
          cwd: "../..",
          env: { ...process.env, GATEWAY_KEY: apiKey },
          encoding: "utf8",
        }),
      ) as string[];
    } catch {
      return []; // not in the Gateway's settings yet
    }
  };
  await expect.poll(listModels, { timeout: 15_000 }).toEqual(["test-small"]);

  // Step 1.19 is done when the first real answer travels through the whole product and its cost is correct.
  // The finance admins priced test-small at $0.10 and $0.40 for a million input and output tokens. In units of
  // $0.0000000001, the ten decimals every cost keeps, that is 1,000 for each input token and 4,000 for each output
  // token: whole numbers, so nothing is rounded here either.
  const asked = JSON.parse(
    execFileSync("uv", ["run", "--no-sync", "python", "infrastructure/ci/ask-model.py", "test-small"], {
      cwd: "../..",
      env: { ...process.env, GATEWAY_KEY: apiKey },
      encoding: "utf8",
    }),
  ) as {
    answered: boolean;
    prompt_tokens: number;
    completion_tokens: number;
    cost: { total_usd: string; is_complete: boolean };
    model: string;
  };
  const costOf = (input: number, output: number) => {
    const tenths = BigInt(input) * 1000n + BigInt(output) * 4000n;
    const rest = (tenths % 10_000_000_000n).toString().padStart(10, "0");
    return { total_usd: `${tenths / 10_000_000_000n}.${rest}`, is_complete: true };
  };
  expect(asked.answered && asked.model === "test-small").toBe(true);
  expect(asked.cost).toEqual(costOf(asked.prompt_tokens, asked.completion_tokens));

  // The official JavaScript library, as an application would use it, gets the same: normally and streamed.
  type WithGateway = { gateway?: { cost: unknown; model: string } };
  const js = new OpenAI({ baseURL: "http://127.0.0.1:8000/v1", apiKey, maxRetries: 0 });
  const question = {
    model: "test-small",
    messages: [{ role: "user" as const, content: "Hello, test model." }],
  };
  const reply = await js.chat.completions.create({ ...question, max_completion_tokens: 40 });
  expect(reply.choices[0]?.message.content).toBeTruthy();
  expect((reply as WithGateway).gateway?.cost).toEqual(
    costOf(reply.usage?.prompt_tokens ?? 0, reply.usage?.completion_tokens ?? 0),
  );
  const parts = [];
  for await (const part of await js.chat.completions.create({
    ...question,
    max_completion_tokens: 40,
    stream: true,
    stream_options: { include_usage: true },
  })) {
    parts.push(part);
  }
  const last = parts.at(-1);
  expect(parts.map((p) => p.choices[0]?.delta.content ?? "").join("")).toBeTruthy();
  expect((last as WithGateway | undefined)?.gateway?.cost).toEqual(
    costOf(last?.usage?.prompt_tokens ?? 0, last?.usage?.completion_tokens ?? 0),
  );
  // A stream that breaks off ends with our error, which the library raises.
  const cut = await js.chat.completions.create({
    model: "test-small",
    messages: [{ role: "user", content: "Tell me a story [test:cut-off]" }],
    stream: true,
  });
  await expect(async () => {
    for await (const _ of cut) {
      // read to the end
    }
  }).rejects.toMatchObject({ code: "provider_error" });

  await page.goto("/sign-in?lang=ar-XB"); // the Arabic font too
  await page.evaluate(() => document.fonts.ready);
  expect(blocked).toEqual([]);
});
