import { type APIRequestContext, type Browser, expect, type Page, test } from "@playwright/test";
import { codeFor } from "../e2e/totp";
import en from "../src/locales/en.json" with { type: "json" };

// Done when (1.12): a person goes from an empty copy to a signed-in platform owner, using only the website.
// Done when (1.13): that owner sets up a customer completely, without touching the server: an organization, its
// first administrator, a project, a team, an invited person, a changed role, and that change in the audit log.
// SETUP_LINK is printed by `docker compose exec control python -m llm_control.setup_link`.
declare const process: { env: Record<string, string | undefined> }; // Node's, without its type package
const SETUP_LINK = process.env.SETUP_LINK ?? "";
const OWNER = { name: "Dana Fictional", email: "made-up-owner@northwind.example" };
const PASSWORD = `made-up ${crypto.randomUUID()}`; // never the same twice, and never kept
const CUSTOMER = "Northwind Trading";
const ADMIN = { name: "Mona Example", email: "made-up-admin@northwind.example" };
const DEVELOPER = { name: "Omar Sample", email: "made-up-developer@northwind.example" };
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
  await field(admin, en.common.email).fill(ADMIN.email);
  await field(admin, en.common.password).fill(PASSWORD);
  await admin.getByRole("button", { name: en.signIn.submit }).click();
  await expect(admin.getByRole("heading", { name: en.protect.title })).toBeVisible(); // every customer starts so
  const adminApp =
    (await admin.getByRole("link", { name: en.setup.code.openApp }).getAttribute("href")) ?? "";
  let adminUsed = await codeFor(adminApp);
  await field(admin, en.setup.code.code).fill(adminUsed);
  await admin.getByRole("button", { name: en.common.continue }).click();
  await admin.getByRole("button", { name: en.setup.recovery.kept }).click();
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

  await page.goto("/sign-in?lang=ar-XB"); // the Arabic font too
  await page.evaluate(() => document.fonts.ready);
  expect(blocked).toEqual([]);
});
