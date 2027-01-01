import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG } from "./fake-api";
import { FAKE } from "./fake-org";

// Every page, checked by axe against WCAG 2.2 level AA, in light and dark, and in the right-to-left test language.
const PAGES: { path: string; who?: "member" | "admin" | "owner" | "new-owner" }[] = [
  { path: "/sign-in" },
  { path: "/sign-in/second-step" },
  { path: "/sign-up" },
  { path: "/verify-email#token=good-link" },
  { path: "/forgot-password" },
  { path: "/reset-password#token=good-link" },
  { path: "/choose-password#token=good-link" },
  { path: "/invitation#token=good-link" },
  { path: "/setup#token=good-link" },
  { path: "/setup/code", who: "new-owner" },
  { path: "/setup/emergency", who: "new-owner" },
  { path: "/protect-account", who: "member" },
  { path: "/waiting", who: "member" },
  { path: `/organizations/${ORG.id}`, who: "admin" },
  { path: `/organizations/${ORG.id}/people`, who: "admin" },
  { path: `/organizations/${ORG.id}/projects`, who: "admin" },
  { path: `/organizations/${ORG.id}/projects/${FAKE.help}`, who: "admin" },
  { path: `/organizations/${ORG.id}/teams/${FAKE.search}`, who: "admin" },
  { path: `/organizations/${ORG.id}/audit`, who: "admin" },
  { path: `/organizations/${ORG.id}/keys`, who: "admin" },
  { path: `/organizations/${ORG.id}/models`, who: "admin" },
  { path: `/organizations/${ORG.id}/settings`, who: "owner" },
  { path: "/region/organizations", who: "owner" },
  { path: "/region/regionModels", who: "owner" },
  { path: "/region", who: "new-owner" },
  { path: "/account", who: "admin" },
  { path: "/no-such-page" },
];

async function check(page: Page) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator("h1").first()).toBeVisible();
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`),
  ).toEqual([]);
}

for (const { path, who } of PAGES) {
  for (const look of ["light", "dark"] as const) {
    test(`${path} meets WCAG 2.2 AA in ${look}`, async ({ page }) => {
      const api = new FakeApi();
      if (who) api.who = who;
      await api.install(page);
      await page.addInitScript((theme) => localStorage.setItem("llm-gateway-theme", theme), look);
      await page.goto(path);
      await check(page);
    });
  }
}

test("the right-to-left test language meets WCAG 2.2 AA", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto("/account?lang=ar-XB");
  await check(page);
});

test("the phone menu and the account menu meet WCAG 2.2 AA when open", async ({ page }, info) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  await page.waitForLoadState("networkidle");
  const name = info.project.name === "phone" ? /Open the menu/ : /Your account/;
  await page.getByRole("button", { name }).click();
  await expect(page.getByRole(info.project.name === "phone" ? "dialog" : "menu")).toBeVisible();
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(result.violations.map((v) => v.id)).toEqual([]);
});

test("a model's page and adding a model meet WCAG 2.2 AA", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  api.confirmed = true;
  const subscription = { id: crypto.randomUUID(), provider_id: api.org.providers[0]?.id };
  api.org.subscriptions.push(subscription);
  api.org.accounts.push({
    id: crypto.randomUUID(),
    subscription_id: subscription.id,
    name: "Test model",
    endpoint_host: "test-model",
    is_self_hosted: true,
    status: "active",
    allowed_here: true,
    current_secret: null,
  });
  const connected = api.org.models.connect("test-embed", "waiting", FAKE.omar);
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}/models/${String(connected.id)}`);
  await expect(page.getByText(en.models.catalog.waitingPrice)).toBeVisible();
  await check(page);
  await page.goto(`/organizations/${ORG.id}/models/add`);
  await page.getByRole("radio", { name: /^test-chat/ }).check();
  await page.getByRole("button", { name: en.models.catalog.testNow }).click();
  await expect(page.getByText(en.models.catalog.priceByFinance)).toBeVisible();
  await check(page);
});

test("the prices tab and its change dialog meet WCAG 2.2 AA, in light and dark", async ({ page }) => {
  for (const look of ["light", "dark"] as const) {
    const api = new FakeApi();
    api.who = "finance";
    api.confirmed = true;
    const chat = api.org.models.model("test-chat");
    api.org.models.prices.push(
      {
        id: crypto.randomUUID(),
        model_id: chat?.id,
        organization_id: ORG.id,
        status: "approved",
        valid_during: { from: "2026-11-01T00:00:00Z", until: null },
        lines: [{ unit: "input_token", from_input_tokens: 0, usd_per_million: "2.00000000" }],
      },
      {
        id: crypto.randomUUID(),
        model_id: chat?.id,
        organization_id: ORG.id,
        status: "proposed",
        source: "Contract 2",
        proposed_by: FAKE.omar,
        valid_during: { from: "2027-03-01T00:00:00Z", until: null },
        lines: [{ unit: "input_token", from_input_tokens: 0, usd_per_million: "1.50000000" }],
      },
    );
    await api.install(page);
    await page.addInitScript((theme) => localStorage.setItem("llm-gateway-theme", theme), look);
    await page.goto(`/organizations/${ORG.id}/models`);
    await page.getByRole("tab", { name: en.models.tabs.prices }).click();
    await expect(page.getByText("$2.00").filter({ visible: true }).first()).toBeVisible();
    await check(page);
    await page.getByRole("button", { name: en.prices.change }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await check(page);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

test("the provider accounts, a secret's panel and the add dialog meet WCAG 2.2 AA", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  api.confirmed = true;
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}/models`);
  await page.getByRole("button", { name: en.models.addAccount }).click();
  const dialog = page.getByRole("dialog", { name: en.models.addTitle });
  await dialog.getByLabel(en.common.name, { exact: true }).fill("OpenAI, UAE");
  await dialog.getByLabel(en.models.address, { exact: true }).fill("https://api.openai.com/v1");
  await dialog.getByLabel(en.models.secret, { exact: true }).fill("good-made-up-key-ab12");
  await dialog.getByRole("button", { name: en.models.testAndSave }).click();
  await expect(dialog.getByRole("status")).toBeVisible();
  await check(page);
  await dialog.getByRole("button", { name: en.common.close }).last().click();
  await page
    .getByRole("button", { name: /OpenAI, UAE/ })
    .filter({ visible: true })
    .click();
  await expect(page.getByLabel(en.models.newSecret)).toBeVisible();
  await check(page);
});
