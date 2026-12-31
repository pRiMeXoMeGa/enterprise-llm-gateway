import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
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
  { path: `/organizations/${ORG.id}/settings`, who: "owner" },
  { path: "/region/organizations", who: "owner" },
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
