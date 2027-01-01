import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG } from "./fake-api";
import { FAKE } from "./fake-org";

// Step 1.13: people, projects, teams, settings and the audit log, against the fake API. The server's own
// refusals are tested in services/control/tests: here each role sees only what it may use.
const at = (page: string) => `/organizations/${ORG.id}/${page}`;
const field = (page: Page, label: string) => page.getByLabel(label, { exact: true });

async function open(page: Page, path: string, who: FakeApi["who"] = "admin") {
  const api = new FakeApi();
  api.who = who;
  await api.install(page);
  await page.goto(path);
  return api;
}

test("an admin invites people to a project, and sees the invitation", async ({ page }) => {
  const api = await open(page, at("people"));
  await page.getByRole("button", { name: en.people.invite }).click();
  const dialog = page.getByRole("dialog", { name: en.people.inviteTitle });
  await dialog.getByRole("button", { name: en.people.send }).click();
  await expect(dialog.getByText(en.common.required).first()).toBeVisible(); // nothing sent while it is wrong
  await field(page, en.people.addresses).fill(
    "noor@northwind.example\nNoor@northwind.example, sam@northwind.example",
  );
  await dialog.getByLabel(en.people.role, { exact: true }).selectOption("developer");
  await dialog.getByLabel(en.people.project, { exact: true }).selectOption(FAKE.help);
  await expect(dialog.getByText(en.roles.developer.long)).toBeVisible(); // the role is explained where it is chosen
  await dialog.getByRole("button", { name: en.people.send }).click();
  await expect(dialog.getByRole("status")).toHaveText("2 invitations were sent.");
  expect(api.calls.find((c) => c.method === "POST" && c.path.endsWith("/invitations"))?.body).toEqual({
    emails: ["noor@northwind.example", "sam@northwind.example"],
    role_code: "developer",
    project_id: FAKE.help,
  });
  await dialog.getByRole("button", { name: en.common.close }).first().click();
  await expect(page.getByText("noor@northwind.example").filter({ visible: true })).toBeVisible();
});

test("an admin changes a person's role, and finds the change in the audit log", async ({ page }) => {
  const api = await open(page, at("people"));
  await page
    .getByRole("button", { name: /Omar Example/ })
    .first()
    .click();
  const panel = page.getByRole("region", { name: "Omar Example" });
  await expect(panel.getByText(en.roles.analyst.text)).toBeVisible();
  await panel.getByRole("radio", { name: new RegExp(en.roles.analyst.name) }).check();
  await panel.getByRole("button", { name: en.common.save, exact: true }).click();
  await expect(panel.getByRole("status")).toHaveText(en.people.roleSaved);
  // The new role first, then the old one taken away, so nobody is ever left without one.
  const order = api.calls.filter((c) => c.path.includes("/role-assignments")).map((c) => c.method);
  expect(order).toEqual(["POST", "DELETE"]);
  await expect(panel.getByRole("list", { name: en.people.currentRoles })).toHaveText(en.roles.analyst.name);

  await page.goto(at("audit"));
  await page.getByRole("button", { name: en.audit.actions.role_give }).first().click();
  const entry = page.getByRole("region", { name: `Dana Fictional: ${en.audit.actions.role_give}` });
  await expect(entry).toContainText(en.audit.fields.role_code);
  await expect(entry).toContainText("analyst");
  await expect(entry).toContainText(en.audit.cannotChange);
});

test("an admin approves a waiting person and cannot change themselves", async ({ page }) => {
  await open(page, at("people"));
  await page
    .getByRole("button", { name: /Lina Sample/ })
    .first()
    .click();
  const panel = page.getByRole("region", { name: "Lina Sample" });
  await panel.getByRole("button", { name: en.people.approve }).click();
  await expect(panel.getByText(en.people.states.active)).toBeVisible();
  await page
    .getByRole("button", { name: /Dana Fictional/ })
    .first()
    .click();
  const mine = page.getByRole("region", { name: "Dana Fictional" });
  await expect(mine.getByRole("button", { name: en.people.suspend })).toHaveCount(0);
  await expect(mine.getByRole("radio")).toHaveCount(0);
});

test("giving the right to read saved prompts needs an end date and a reason", async ({ page }) => {
  const api = await open(page, at("people"));
  await page
    .getByRole("button", { name: /Omar Example/ })
    .first()
    .click();
  const panel = page.getByRole("region", { name: "Omar Example" });
  await panel.getByRole("switch", { name: new RegExp(en.people.mayReadPrompts) }).check({ force: true });
  const until = new Date(Date.now() + 7 * 86_400_000).toISOString().slice(0, 10);
  await panel.getByLabel(en.people.readUntil, { exact: true }).fill(until);
  await panel.getByLabel(en.common.reason, { exact: true }).fill("Checking a reported mistake");
  await panel.getByRole("button", { name: en.people.allowReading }).click();
  await expect(panel.getByRole("switch")).toBeChecked();
  const given = api.calls.find((c) => c.method === "POST" && c.path.endsWith("/role-assignments"))?.body as {
    role_code: string;
    reason: string;
    expires_at: string;
  };
  expect(given.role_code).toBe("prompt_reader");
  expect(given.reason).toBe("Checking a reported mistake");
  expect(given.expires_at.slice(0, 10) >= until.slice(0, 8)).toBe(true);
});

test("an admin creates a project and a team with its lead and members", async ({ page }) => {
  const api = await open(page, at("projects"));
  await expect(page.getByText(en.projects.noBudget).first()).toBeVisible(); // budgets come later
  await page.getByRole("button", { name: en.projects.newProject }).click();
  const project = page.getByRole("dialog", { name: en.projects.newProject });
  await project.getByLabel(en.common.name, { exact: true }).fill("Returns desk");
  await expect(project.getByText(en.projects.notSaved)).toBeVisible();
  await project.getByRole("button", { name: en.projects.create }).click();
  await expect(page.getByRole("link", { name: "Returns desk" })).toBeVisible();

  await page.getByRole("button", { name: en.projects.newTeam }).click();
  const team = page.getByRole("dialog", { name: en.projects.newTeam });
  await team.getByLabel(en.common.name, { exact: true }).fill("Returns team");
  await team.getByLabel(en.projects.project, { exact: true }).selectOption(FAKE.help);
  await team.getByLabel(en.projects.lead, { exact: true }).selectOption(FAKE.sara);
  await team.getByRole("checkbox", { name: /Omar Example/ }).check();
  await team.getByRole("button", { name: en.projects.createTeam }).click();
  await expect(page.getByRole("link", { name: "Returns team" })).toBeVisible();
  const people = api.calls.find((c) => c.method === "PUT" && c.path.endsWith("/members"))?.body;
  expect(people).toEqual([
    { user_id: FAKE.sara, is_lead: true },
    { user_id: FAKE.omar, is_lead: false },
  ]);

  await page.getByRole("link", { name: "Returns team" }).click();
  await expect(page.getByRole("heading", { name: "Returns team" })).toBeVisible();
  await expect(page.getByText(en.team.lead).first()).toBeVisible();
});

test("a team page adds a person, and names the lead", async ({ page }) => {
  const api = await open(page, `/organizations/${ORG.id}/teams/${FAKE.search}`);
  await expect(page.getByRole("heading", { name: "Search team" })).toBeVisible();
  await page.getByRole("button", { name: en.team.add }).click();
  const dialog = page.getByRole("dialog", { name: en.team.add });
  await dialog.getByLabel(en.team.person, { exact: true }).selectOption(FAKE.dana);
  await dialog.getByRole("button", { name: en.team.add }).click();
  await expect(dialog).toBeHidden();
  expect(api.calls.findLast((c) => c.method === "PUT")?.body).toEqual([
    { user_id: FAKE.sara, is_lead: true },
    { user_id: FAKE.omar, is_lead: false },
    { user_id: FAKE.dana, is_lead: false },
  ]);
});

test("when someone else changed the settings meanwhile, the second person sees what and tries again", async ({
  page,
}) => {
  const api = await open(page, at("settings"));
  const name = field(page, en.settings.fields.name);
  await expect(name).toHaveValue("Northwind Traders");
  await name.fill("Northwind Group");
  api.org.changeBehind("organization", { name: "Northwind Trading", require_second_factor: false });
  await page.getByRole("button", { name: en.common.saveChanges }).click();
  const notice = page.getByRole("alert").filter({ hasText: en.changes.title });
  await expect(notice).toContainText("Northwind Trading");
  await expect(notice).toContainText(en.settings.fields.require_second_factor);
  await notice.getByRole("button", { name: en.changes.retry }).click();
  await expect(page.getByRole("status")).toHaveText(en.common.saved);
  // The second try sent only this person's change, with the newest version.
  const tries = api.calls.filter((c) => c.method === "PATCH" && c.path === `/organizations/${ORG.id}`);
  expect(tries.map((c) => c.body)).toEqual([{ name: "Northwind Group" }, { name: "Northwind Group" }]);
  expect(api.org.organization.data.require_second_factor).toBe(false); // their change stays
});

test("on a project, keeping the other person's version drops this change", async ({ page }) => {
  const api = await open(page, `/organizations/${ORG.id}/projects/${FAKE.help}`);
  await page.getByRole("radio", { name: new RegExp(en.project.saving.failed.name) }).check();
  api.org.changeBehind("project", { name: "Customer care" });
  await page.getByRole("button", { name: en.common.saveChanges }).click();
  const notice = page.getByRole("alert").filter({ hasText: en.changes.title });
  await expect(notice).toContainText("Customer care");
  await notice.getByRole("button", { name: en.changes.keep }).click();
  await expect(page.getByRole("heading", { name: "Customer care" })).toBeVisible();
  await expect(page.getByRole("radio", { name: new RegExp(en.project.saving.off.name) })).toBeChecked();
  expect(api.org.projects[0]?.data.content_logging).toBe("off");
});

test("settings show the region, which cannot change, and the company sign-in", async ({ page }) => {
  const api = await open(page, at("settings"));
  await expect(page.getByText(en.settings.regionFixed)).toBeVisible();
  await expect(page.getByText(en.settings.emergency)).toHaveCount(0); // for platform owners only
  await field(page, en.settings.newDomain).fill("northwind.example");
  await page.getByRole("button", { name: en.settings.addDomain }).click();
  await expect(page.getByText("_llm-gateway.northwind.example TXT made-up-proof-value")).toBeVisible();
  expect(api.calls.some((c) => c.method === "POST" && c.path.endsWith("/domains"))).toBe(true);
});

test("settings show which version of the settings each Gateway copy uses", async ({ page }, info) => {
  await open(page, at("settings"));
  // A table on a computer, a list of cards on a phone.
  const [shape, item] =
    info.project.name === "phone" ? (["list", "listitem"] as const) : (["table", "row"] as const);
  const copies = page.getByRole(shape, { name: en.settings.copies });
  await expect(copies.getByRole(item).filter({ hasText: "gateway-1" })).toContainText("Version 4");
  await expect(copies.getByRole(item).filter({ hasText: "gateway-2" })).toContainText("Version 3");
  const versions = page.getByRole(shape, { name: en.settings.versions });
  await expect(versions.getByRole(item).filter({ hasText: "Version" })).toHaveCount(
    info.project.name === "phone" ? 2 : 3,
  );
});

test("a platform owner sees the warning until there are two emergency accounts", async ({ page }) => {
  await open(page, at("settings"), "owner");
  await expect(page.getByText(en.settings.needTwo_one)).toBeVisible();
});

// Each role sees only the menu items and buttons it may use (docs/screens.md).
const ROLES: { who: FakeApi["who"]; menu: string[]; hidden: string[] }[] = [
  {
    who: "admin",
    menu: [en.menu.people, en.menu.projects, en.menu.audit, en.menu.settings],
    hidden: [],
  },
  { who: "auditor", menu: [en.menu.people, en.menu.projects, en.menu.audit, en.menu.settings], hidden: [] },
  { who: "analyst", menu: [en.menu.projects], hidden: [en.menu.people, en.menu.audit, en.menu.settings] },
  {
    who: "project-admin",
    menu: [en.menu.projects],
    hidden: [en.menu.people, en.menu.audit, en.menu.settings],
  },
  { who: "member", menu: [en.menu.projects], hidden: [en.menu.people, en.menu.audit, en.menu.settings] },
];

for (const { who, menu, hidden } of ROLES) {
  test(`${who}: the menu and the buttons show only what this role may use`, async ({ page }, info) => {
    await open(page, at("projects"), who);
    await expect(page.getByRole("heading", { name: en.projects.title })).toBeVisible();
    if (info.project.name === "phone") await page.getByRole("button", { name: en.common.showMenu }).click();
    const nav = page.getByRole("navigation").last();
    for (const item of menu) await expect(nav.getByRole("link", { name: item, exact: true })).toBeVisible();
    for (const item of hidden)
      await expect(nav.getByRole("link", { name: item, exact: true })).toHaveCount(0);
    if (info.project.name === "phone") await page.keyboard.press("Escape");

    const admin = who === "admin";
    await expect(page.getByRole("button", { name: en.projects.newProject })).toHaveCount(admin ? 1 : 0);
    await expect(page.getByRole("button", { name: en.projects.newTeam })).toHaveCount(
      admin || who === "project-admin" ? 1 : 0,
    );
    if (menu.includes(en.menu.people)) {
      await page.goto(at("people"));
      await expect(page.getByRole("heading", { name: en.people.title })).toBeVisible();
      await expect(page.getByRole("button", { name: en.people.invite })).toHaveCount(admin ? 1 : 0);
    } else {
      // A page outside the menu says so, without asking the server for its data.
      await page.goto(at("people"));
      await expect(page.getByRole("alert")).toContainText(en.errors.not_allowed);
    }
    if (menu.includes(en.menu.settings)) {
      await page.goto(at("settings"));
      await expect(field(page, en.settings.fields.name)).toBeVisible();
      await expect(page.getByRole("button", { name: en.common.saveChanges })).toHaveCount(admin ? 1 : 0);
      await expect(field(page, en.settings.fields.name)).toBeEnabled({ enabled: admin });
    }
  });
}

test("a project admin may change their project, and sees the names to choose from", async ({ page }) => {
  await open(page, `/organizations/${ORG.id}/projects/${FAKE.help}`, "project-admin");
  await expect(page.getByRole("button", { name: en.common.saveChanges })).toBeVisible();
  await expect(
    page.getByLabel(en.project.fields.owner_id).locator("option", { hasText: "Omar Example" }),
  ).toHaveCount(1);
  await page.goto(`/organizations/${ORG.id}/projects/${FAKE.legal}`);
  await expect(page.getByRole("button", { name: en.common.saveChanges })).toHaveCount(0);
});

test("a platform owner creates an organization and brings back a suspended one", async ({ page }) => {
  const api = await open(page, "/region/organizations", "owner");
  await expect(page.getByText("0.0%").filter({ visible: true })).toBeVisible(); // budget used, from the one formula
  await expect(
    page.getByText(en.organizations.states.suspended).filter({ visible: true }).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Bring back Falcon Logistics" }).click();
  const dialog = page.getByRole("dialog", { name: "Bring back Falcon Logistics?" });
  await dialog.getByLabel(en.common.reason, { exact: true }).fill("The contract was renewed");
  await dialog.getByRole("button", { name: en.organizations.restoreNow }).click();
  await expect(page.getByRole("button", { name: "Suspend Falcon Logistics" })).toBeVisible();

  const form = page.getByRole("region", { name: en.organizations.new });
  await form.getByLabel(en.organizations.name, { exact: true }).fill("Palm Clinics");
  await form.getByLabel(en.organizations.firstAdmin, { exact: true }).fill("reem@palm.example");
  await form.getByLabel(en.organizations.budget, { exact: true }).fill("12.345");
  await form.getByRole("button", { name: en.organizations.create }).click();
  await expect(form.getByText(en.organizations.budgetWrong)).toBeVisible();
  await form.getByLabel(en.organizations.budget, { exact: true }).fill("500");
  await form.getByRole("button", { name: en.organizations.create }).click();
  await expect(form.getByRole("status")).toContainText("Palm Clinics");
  expect(api.calls.find((c) => c.method === "POST" && c.path === "/region/organizations")?.body).toEqual({
    name: "Palm Clinics",
    slug: "palm-clinics",
    first_admin_email: "reem@palm.example",
    monthly_budget_usd: "500",
  });
});

test("a platform owner makes a member of a company its finance admin", async ({ page }) => {
  const api = await open(page, "/region/organizations", "owner");
  api.confirmed = true;
  const o = en.organizations;
  const panel = page.getByRole("region", { name: o.finance });
  await panel.getByLabel(o.company, { exact: true }).selectOption({ label: ORG.name });
  await panel.getByLabel(o.person, { exact: true }).selectOption({ label: "Omar Example" });
  await panel.getByRole("button", { name: o.makeFinance }).click();
  await expect(panel.getByRole("status")).toHaveText(o.madeFinance.replace("{{name}}", "Omar Example"));
  expect(api.calls.find((c) => c.method === "POST" && c.path.endsWith("/role-assignments"))?.body).toEqual({
    user_id: FAKE.omar,
    role_code: "finance_admin",
  });
});

test("the account page names my roles", async ({ page }) => {
  await open(page, "/account", "project-admin");
  await expect(page.getByText(`${en.roles.project_admin.name}, ${en.account.oneProject}`)).toBeVisible();
});

// Findings of the review of step 1.13 -------------------------------------------------------------------------

const omar = async (page: Page) => {
  await page
    .getByRole("button", { name: /Omar Example/ })
    .first()
    .click();
  return page.getByRole("region", { name: "Omar Example" });
};

test("changing one role keeps a person's other roles, and an unchanged form sends nothing", async ({
  page,
}) => {
  const api = new FakeApi();
  api.who = "admin";
  const developer = api.org.roles.find((r) => r.user_id === FAKE.omar);
  api.org.roles.push({
    ...developer,
    id: crypto.randomUUID(),
    role_code: "analyst",
    project_id: null,
  } as never);
  await api.install(page);
  await page.goto(at("people"));
  const panel = await omar(page);
  const roles = panel.getByRole("list", { name: en.people.currentRoles });
  await expect(roles.getByRole("listitem")).toHaveCount(2);
  await expect(panel.getByRole("button", { name: en.common.save, exact: true })).toBeDisabled();
  await panel.getByRole("radio", { name: new RegExp(en.roles.auditor.name) }).check();
  await panel.getByRole("button", { name: en.common.save, exact: true }).click();
  await expect(panel.getByRole("status")).toHaveText(en.people.roleSaved);
  await expect(roles).toContainText(en.roles.analyst.name); // the other role stays
  await expect(roles).toContainText(en.roles.auditor.name);
  await expect(roles).not.toContainText(en.roles.developer.name);
  // A role can also be taken away by itself.
  await roles.getByRole("button", { name: `${en.people.takeAway} ${en.roles.analyst.name}` }).click();
  await expect(roles.getByRole("listitem")).toHaveCount(1);
});

test("a role change that fails halfway shows the roles the person really has", async ({ page }) => {
  const api = await open(page, at("people"));
  await page.route("**/role-assignments/*", (route) =>
    route.request().method() === "DELETE"
      ? route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            error: { message: "x", type: "x", param: null, code: "last_admin", request_id: "r" },
          }),
        })
      : route.fallback(),
  );
  const panel = await omar(page);
  await panel.getByRole("radio", { name: new RegExp(en.roles.analyst.name) }).check();
  await panel.getByRole("button", { name: en.common.save, exact: true }).click();
  await expect(panel.getByText(en.errors.last_admin)).toBeVisible();
  const roles = panel.getByRole("list", { name: en.people.currentRoles });
  await expect(roles).toContainText(en.roles.analyst.name);
  await expect(roles).toContainText(en.roles.developer.name);
  expect(api.org.roles.filter((r) => r.user_id === FAKE.omar)).toHaveLength(2);
});

test("a refused suspend leaves the person as they were; a done one shows in the list", async ({ page }) => {
  await open(page, at("people"));
  let refuse = true;
  await page.route("**/members/*", (route) =>
    route.request().method() === "PATCH" && refuse
      ? route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            error: { message: "x", type: "x", param: null, code: "last_admin", request_id: "r" },
          }),
        })
      : route.fallback(),
  );
  const panel = await omar(page);
  await panel.getByRole("button", { name: en.people.suspend, exact: true }).click();
  await expect(panel.getByText(en.errors.last_admin)).toBeVisible();
  await expect(panel.getByText(en.people.states.active, { exact: true })).toBeVisible();
  await expect(panel.getByRole("button", { name: en.people.restore, exact: true })).toHaveCount(0);

  refuse = false;
  await panel.getByRole("button", { name: en.people.suspend, exact: true }).click();
  await expect(panel.getByRole("button", { name: en.people.restore, exact: true })).toBeVisible();
  const row = page.getByRole("row", { name: /Omar Example/ }).filter({ visible: true });
  const card = page.getByRole("listitem").filter({ hasText: "Omar Example" }).filter({ visible: true });
  await expect(row.or(card).first()).toContainText(en.people.states.suspended);
});

for (const who of ["analyst", "member"] as const) {
  test(`${who}: project and team pages work without the list of names, and never ask for it`, async ({
    page,
  }) => {
    const api = await open(page, at(`projects/${FAKE.help}`), who);
    await expect(page.getByRole("heading", { name: "Customer help" })).toBeVisible();
    await expect(page.getByText(en.projects.choosePerson)).toHaveCount(0);
    await expect(page.getByText(en.projects.namesHidden).first()).toBeVisible();
    await page.goto(at(`teams/${FAKE.search}`));
    await expect(page.getByRole("heading", { name: "Search team" })).toBeVisible();
    await expect(page.getByText(en.team.someone)).toHaveCount(0);
    expect(api.calls.filter((c) => c.path.endsWith("/member-names"))).toEqual([]);
  });
}

test("adding a person to a team keeps a change someone else made meanwhile", async ({ page }) => {
  const api = await open(page, at(`teams/${FAKE.search}`));
  await expect(page.getByRole("heading", { name: "Search team" })).toBeVisible();
  await expect(page.getByText("Omar Example", { exact: true }).filter({ visible: true })).toBeVisible();
  api.org.teamMembers = api.org.teamMembers.filter((m) => m.user_id !== FAKE.omar); // someone else took Omar out
  await page.getByRole("button", { name: en.team.add }).click();
  const dialog = page.getByRole("dialog", { name: en.team.add });
  await dialog.getByLabel(en.team.person, { exact: true }).selectOption({ label: "Dana Fictional" });
  await dialog.getByRole("button", { name: en.team.add, exact: true }).click();
  await expect.poll(() => api.calls.some((c) => c.method === "PUT")).toBe(true);
  const sent = api.calls.findLast((c) => c.method === "PUT")?.body as { user_id: string }[];
  expect(sent.map((p) => p.user_id).sort()).toEqual([FAKE.dana, FAKE.sara].sort());
});

test("a new team whose people could not be added is not made twice", async ({ page }) => {
  const api = await open(page, at("projects"));
  let refuse = true;
  await page.route("**/teams/*/members", (route) => {
    if (route.request().method() !== "PUT" || !refuse) return route.fallback();
    refuse = false; // only the first try fails
    return route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({
        error: { message: "x", type: "x", param: null, code: "not_active", request_id: "r" },
      }),
    });
  });
  await page.getByRole("button", { name: en.projects.newTeam }).click();
  const dialog = page.getByRole("dialog", { name: en.projects.newTeam });
  await dialog.getByLabel(en.common.name, { exact: true }).fill("Billing team");
  await dialog.getByLabel(en.projects.lead, { exact: true }).selectOption({ label: "Omar Example" });
  await dialog.getByRole("button", { name: en.projects.createTeam }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: en.projects.createTeam }).click();
  await expect(dialog).toHaveCount(0);
  expect(api.calls.filter((c) => c.method === "POST" && c.path.endsWith("/teams"))).toHaveLength(1);
});

test("an audit entry with an action not in the language file is shown in plain words", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  api.org.audit.unshift({
    id: crypto.randomUUID(),
    position: 1,
    happened_at: new Date().toISOString(),
    actor_kind: "user",
    actor_id: FAKE.dana,
    action: "thing.made_up",
    is_write: true,
    succeeded: true,
    resource_kind: "thing",
    resource_id: null,
    before_value: null,
    after_value: null,
    reason: null,
    ip_address: null,
  });
  await api.install(page);
  await page.goto(at("audit"));
  await expect(page.getByText(en.audit.otherAction).filter({ visible: true }).first()).toBeVisible();
  await expect(page.getByText("thing.made_up")).toHaveCount(0);
});
