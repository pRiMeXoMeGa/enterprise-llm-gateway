import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG } from "./fake-api";
import { FAKE } from "./fake-org";

// Step 1.18: API keys, against the fake API. Who may see and change which key is tested on the server, in
// services/control/tests/test_api_keys.py: here the page shows a new key once, replaces it and revokes it.
const at = (page: string) => `/organizations/${ORG.id}/${page}`;
const field = (page: Page, label: string) => page.getByLabel(label, { exact: true });

async function open(page: Page, who: FakeApi["who"] = "admin") {
  const api = new FakeApi();
  api.who = who;
  await api.install(page);
  await page.goto(at("keys"));
  return api;
}

async function confirmIfAsked(page: Page) {
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await confirm.getByLabel(en.secondStep.code).fill("123456");
  await confirm.getByRole("button", { name: en.common.continue }).click();
}

test("a key is made for a project, shown once, and listed only by its ends", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  const [chat] = api.org.models.catalog;
  api.org.models.projectModels.push({
    project_id: FAKE.legal,
    model_id: chat?.id,
    granted_at: "2026-12-01T09:00:00Z",
  });
  await api.install(page);
  await page.goto(at("keys"));
  await expect(page.getByRole("heading", { name: en.keys.title, level: 1 })).toBeVisible();
  await expect(page.getByText("gw_uae_Qx7m…k2Pz").filter({ visible: true })).toBeVisible();
  await page.getByRole("button", { name: en.keys.new }).click();
  const dialog = page.getByRole("dialog", { name: en.keys.new });
  await dialog.getByRole("button", { name: en.keys.make }).click();
  await expect(dialog.getByText(en.common.required)).toBeVisible(); // nothing sent without a name
  await field(page, en.keys.name).fill("Invoice reader");
  await dialog.getByLabel(en.keys.project, { exact: true }).selectOption(FAKE.legal);
  await field(page, en.keys.addresses).fill("10.1.2.3, 192.168.0.0/16");
  await dialog.getByRole("checkbox", { name: "test-chat" }).check(); // only a model of the project chosen
  await dialog.getByRole("button", { name: en.keys.make }).click();
  await confirmIfAsked(page); // making a key asks for a fresh code first
  const shown = page.getByRole("dialog", { name: "Your new key: Invoice reader" });
  const key = (await shown.locator("code").textContent()) ?? "";
  expect(key).toMatch(/^gw_uae_/);
  const sent = api.calls.find((c) => c.method === "POST" && c.path.endsWith("/api-keys"))?.body as Record<
    string,
    unknown
  >;
  expect(sent).toMatchObject({
    project_id: FAKE.legal,
    team_id: null,
    name: "Invoice reader",
    allowed_ips: ["10.1.2.3", "192.168.0.0/16"],
    model_ids: [chat?.id],
  });
  await shown.getByRole("button", { name: en.keys.done }).click();
  // Once closed, the whole key is nowhere on the page: only its start and its last four letters.
  await expect(page.getByText(key)).toHaveCount(0);
  await expect(
    page.getByText(`${key.slice(0, 11)}…${key.slice(-4)}`).filter({ visible: true }),
  ).toBeVisible();
});

test("replacing a key keeps the old one working for the chosen hours; revoking stops it", async ({
  page,
}) => {
  const api = await open(page);
  api.confirmed = true;
  // The old key, by its start: a table row on a computer, a card on a phone.
  const old = page.locator("tr, li").filter({ hasText: "gw_uae_Qx7m", visible: true });
  await old.getByRole("button", { name: en.keys.rotate }).click();
  const dialog = page.getByRole("dialog", { name: "Replace Help desk bot" });
  await field(page, en.keys.overlap).fill("200");
  await dialog.getByRole("button", { name: en.keys.rotate }).click();
  expect(api.calls.some((c) => c.path.endsWith("/rotate"))).toBe(false); // more than a week is refused here
  await field(page, en.keys.overlap).fill("2");
  await dialog.getByRole("button", { name: en.keys.rotate }).click();
  await page
    .getByRole("dialog", { name: "Your new key: Help desk bot" })
    .getByRole("button", { name: en.keys.done })
    .click();
  expect(api.calls.find((c) => c.path.endsWith("/rotate"))?.body).toEqual({ overlap_hours: 2 });
  await expect(page.getByText(en.keys.state.replaced).filter({ visible: true })).toBeVisible();
  await expect(old).toContainText(en.keys.state.replaced);
  await old.getByRole("button", { name: en.keys.revoke }).click();
  const sure = page.getByRole("dialog", { name: "Revoke Help desk bot?" });
  await sure.getByRole("button", { name: en.keys.revoke }).click();
  await expect(page.getByText(en.keys.state.revoked).filter({ visible: true })).toBeVisible();
  expect(api.calls.filter((c) => c.method === "DELETE" && c.path.includes("/api-keys/"))).toHaveLength(1);
});

test("someone who may only read keys sees them, without buttons to change them", async ({ page }) => {
  await open(page, "auditor");
  await expect(page.getByText("gw_uae_Qx7m…k2Pz").filter({ visible: true })).toBeVisible();
  await expect(page.getByRole("button", { name: en.keys.revoke })).toHaveCount(0);
  await expect(page.getByRole("button", { name: en.keys.rotate })).toHaveCount(0);
  await expect(page.getByRole("button", { name: en.keys.new })).toHaveCount(0);
});

test("a developer makes keys only in their own project; an analyst does not see keys", async ({ page }) => {
  await open(page, "member");
  await page.getByRole("button", { name: en.keys.new }).click();
  const projects = page
    .getByRole("dialog", { name: en.keys.new })
    .getByLabel(en.keys.project, { exact: true });
  await expect(projects.locator("option")).toHaveText(["Customer help"]);
  const api = new FakeApi();
  api.who = "analyst";
  await api.install(page);
  await page.goto(at("keys"));
  await expect(page.getByRole("button", { name: en.keys.new })).toHaveCount(0);
  await expect(page.getByRole("link", { name: en.menu.keys })).toHaveCount(0);
});

test("a developer may name only a team they are in; an admin any team of the project", async ({ page }) => {
  const teamsOffered = async () => {
    await page.getByRole("button", { name: en.keys.new }).click();
    const dialog = page.getByRole("dialog", { name: en.keys.new });
    await dialog.getByLabel(en.keys.project, { exact: true }).selectOption(FAKE.help);
    const options = dialog.getByLabel(en.keys.team, { exact: true }).locator("option");
    await expect(options.first()).toHaveText(en.keys.noTeam);
    await page.waitForLoadState("networkidle");
    return options.allTextContents();
  };
  const api = await open(page, "member");
  expect(await teamsOffered()).toEqual([en.keys.noTeam]); // Dana is not in the Search team
  api.org.teamMembers.push({ team_id: FAKE.search, user_id: FAKE.dana, is_lead: false });
  await page.reload();
  expect(await teamsOffered()).toEqual([en.keys.noTeam, "Search team"]);
  await open(page, "admin");
  expect(await teamsOffered()).toEqual([en.keys.noTeam, "Search team"]);
});

test("the team list says so when it cannot be read, and waits while it loads", async ({ page }) => {
  await open(page, "member");
  let refuse = true;
  await page.route("**/teams/*/members?**", (route) => {
    if (!refuse) return route.fallback();
    return route.fulfill({
      status: 403, // a refusal is not tried again by itself, so the message shows at once
      contentType: "application/json",
      body: JSON.stringify({
        error: { message: "x", type: "x", param: null, code: "unknown", request_id: "r" },
      }),
    });
  });
  await page.getByRole("button", { name: en.keys.new }).click();
  const dialog = page.getByRole("dialog", { name: en.keys.new });
  await dialog.getByLabel(en.keys.project, { exact: true }).selectOption(FAKE.help);
  await expect(dialog.getByRole("alert")).toContainText(en.states.errorTitle);
  await expect(dialog.getByLabel(en.keys.team, { exact: true })).toBeDisabled();
  refuse = false;
  await dialog.getByRole("button", { name: en.common.tryAgain }).click();
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  await expect(dialog.getByLabel(en.keys.team, { exact: true })).toBeEnabled();
});

test("replacing a key whose team one has left says what to do", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  await page.route("**/api-keys/*/rotate", (route) =>
    route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        error: { message: "x", type: "x", param: null, code: "key_team_left", request_id: "r" },
      }),
    }),
  );
  const old = page.locator("tr, li").filter({ hasText: "gw_uae_Qx7m", visible: true });
  await old.getByRole("button", { name: en.keys.rotate }).click();
  const dialog = page.getByRole("dialog", { name: "Replace Help desk bot" });
  await field(page, en.keys.overlap).fill("2");
  await dialog.getByRole("button", { name: en.keys.rotate }).click();
  await expect(dialog).toContainText(en.errors.key_team_left);
});
