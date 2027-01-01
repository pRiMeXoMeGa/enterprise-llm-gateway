import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG } from "./fake-api";

// Step 1.16: the Prices tab, its calculator, changing and declining a price, and the region's exchange rates,
// against the fake API. The server's own rules, such as exact costs and who may approve, are tested in
// services/control/tests and packages/shared/tests.
const p = en.prices;
// The tests run in Node, whose Buffer the browser types of this folder do not describe.
const fileBytes = (text: string) =>
  (
    globalThis as unknown as { Buffer: { from: (t: string) => Parameters<Page["setInputFiles"]>[0] & never } }
  ).Buffer.from(text);
const SOMEONE_ELSE = "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f";

function priced(api: FakeApi) {
  const chat = api.org.models.model("test-chat");
  api.org.models.prices.push({
    id: crypto.randomUUID(),
    model_id: chat?.id,
    organization_id: ORG.id,
    service_tier: "standard",
    status: "approved",
    basis: "contract_price",
    source: "Contract 1",
    valid_during: { from: "2026-11-01T00:00:00Z", until: null },
    proposed_by: SOMEONE_ELSE,
    lines: [
      { unit: "input_token", from_input_tokens: 0, usd_per_million: "2.00000000" },
      { unit: "cached_input_token", from_input_tokens: 0, usd_per_million: "0.20000000" },
      { unit: "output_token", from_input_tokens: 0, usd_per_million: "10.00000000" },
    ],
  });
}

async function openPrices(page: Page, who: FakeApi["who"]) {
  const api = new FakeApi();
  api.who = who;
  api.confirmed = true;
  priced(api);
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}/models`);
  await page.getByRole("tab", { name: en.models.tabs.prices }).click();
  return api;
}

const shown = (page: Page, text: string) =>
  page.getByText(text, { exact: true }).filter({ visible: true }).first();

test("the prices in force and what a day would cost, as the design shows", async ({ page }) => {
  await openPrices(page, "finance");
  await expect(page.getByRole("heading", { name: p.title })).toBeVisible();
  await expect(shown(page, "$2.00")).toBeVisible();
  await expect(shown(page, "$10.00")).toBeVisible();
  // 5,000 requests a day of 1,200 tokens in and 300 out, at $2 and $10 per million.
  const calculator = page.getByRole("heading", { name: p.calculator }).locator("..").locator("..");
  await expect(calculator.getByText("$12.00")).toBeVisible();
  await expect(calculator.getByText("$15.00")).toBeVisible();
  await expect(calculator.getByText("$27.00")).toBeVisible();
  await calculator.getByLabel(p.requestsADay).fill("1000");
  await expect(calculator.getByText("$5.40")).toBeVisible();
  await calculator.getByLabel(p.requestsADay).fill("1.5");
  await expect(calculator.getByText(p.wholeNumbers)).toBeVisible();
});

test("a finance admin asks for a new price, and it waits for a second person", async ({ page }) => {
  const api = await openPrices(page, "finance");
  await page.getByRole("button", { name: p.change }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(p.now.replace("{{price}}", "$2.00"))).toBeVisible();
  await dialog.getByRole("button", { name: p.askApproval }).click();
  await expect(dialog.getByText(en.models.catalog.priceNeeded)).toBeVisible();
  await dialog.getByLabel(en.models.catalog.priceInput).fill("1.80");
  await dialog.getByLabel(p.reason).fill("New contract with the provider");
  await dialog.getByRole("button", { name: p.askApproval }).click();
  await expect(dialog).toBeHidden();
  const proposed = api.calls.filter((x) => x.method === "POST" && x.path.endsWith("/prices")).at(-1)?.body;
  expect(proposed).toMatchObject({
    source: "New contract with the provider",
    lines: [{ unit: "input_token", usd_per_million: "1.80" }],
    valid_during: {},
  });
  // Nobody approves their own: it may only be taken back.
  await expect(page.getByText(en.models.catalog.ownProposal)).toBeVisible();
  await expect(page.getByRole("button", { name: en.models.catalog.approve })).toHaveCount(0);
  await expect(page.getByRole("button", { name: p.takeBack })).toBeVisible();
});

test("a proposal by someone else can be approved or declined with a reason", async ({ page }) => {
  const api = new FakeApi();
  api.who = "finance";
  api.confirmed = true;
  priced(api);
  const chat = api.org.models.model("test-chat");
  api.org.models.prices.push({
    id: crypto.randomUUID(),
    model_id: chat?.id,
    organization_id: ORG.id,
    service_tier: "standard",
    status: "proposed",
    basis: "contract_price",
    source: "Contract 2",
    valid_during: { from: "2027-03-01T00:00:00Z", until: null },
    proposed_by: SOMEONE_ELSE,
    lines: [{ unit: "input_token", from_input_tokens: 0, usd_per_million: "1.50000000" }],
  });
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}/models`);
  await page.getByRole("tab", { name: en.models.tabs.prices }).click();
  const waiting = page.getByRole("heading", { name: p.waiting }).locator("..");
  await expect(waiting.getByText("Contract 2")).toBeVisible();
  await expect(waiting.getByRole("button", { name: en.models.catalog.approve })).toBeVisible();
  await waiting.getByRole("button", { name: p.decline }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: p.decline }).click();
  await expect(dialog.getByText(en.common.required)).toBeVisible();
  await dialog.getByLabel(p.reason).fill("The contract is not signed");
  await dialog.getByRole("button", { name: p.decline }).click();
  await expect(waiting.getByText(p.nothingWaiting)).toBeVisible();
  const declined = api.calls.find((x) => x.path.endsWith("/decline"));
  expect(declined?.body).toEqual({ reason: "The contract is not signed" });
});

test("earlier prices show every approved price with its dates", async ({ page }) => {
  await openPrices(page, "analyst");
  await page.getByRole("button", { name: p.earlier }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByText("test-chat", { exact: true }).filter({ visible: true }).first(),
  ).toBeVisible();
  await expect(dialog.getByText(p.contract).filter({ visible: true }).first()).toBeVisible();
});

test("someone who may only read prices cannot change them", async ({ page }) => {
  await openPrices(page, "analyst");
  await expect(page.getByRole("heading", { name: p.title })).toBeVisible();
  await expect(page.getByRole("button", { name: p.change })).toHaveCount(0);
  await expect(page.getByRole("button", { name: p.import })).toHaveCount(0);
  await expect(page.getByRole("button", { name: p.export })).toBeVisible();
});

test("a price file is only proposed", async ({ page }) => {
  const api = await openPrices(page, "finance");
  const file =
    "provider,model,unit,usd_per_million,source\ntest-model,test-chat,input_token,1.90,Contract 3\n";
  await page
    .getByLabel(p.import)
    .setInputFiles({ name: "prices.csv", mimeType: "text/csv", buffer: fileBytes(file) });
  await expect(page.getByText(p.imported_one.replace("{{count}}", "1"))).toBeVisible();
  expect(api.calls.find((x) => x.path.endsWith("/prices/import"))?.body).toEqual({ text: file });
});

test("the platform owner adds an exchange rate for showing amounts", async ({ page }) => {
  const api = new FakeApi();
  api.who = "owner";
  api.confirmed = true;
  await api.install(page);
  await page.goto("/region/regionModels");
  const r = en.regionModels;
  await expect(page.getByText(r.noRates)).toBeVisible();
  const form = page.getByRole("heading", { name: r.addRate }).locator("..");
  await form.getByLabel(r.currency).fill("USD");
  await form.getByRole("button", { name: r.addRate }).click();
  await expect(form.getByText(r.currencyWrong)).toBeVisible();
  await form.getByLabel(r.currency).fill("aed");
  await form.getByLabel(r.rate, { exact: true }).fill("3.6725");
  await form.getByLabel(r.rateSource).fill("Central bank");
  await form.getByRole("button", { name: r.addRate }).click();
  await expect(shown(page, "3.6725")).toBeVisible();
  const added = api.calls.find((x) => x.method === "POST" && x.path === "/region/exchange-rates");
  expect(added?.body).toMatchObject({ currency: "AED", units_per_usd: "3.6725", source: "Central bank" });
});

test("a failed export says so", async ({ page }) => {
  const api = await openPrices(page, "analyst");
  await page.route("**/api/v1/organizations/*/prices", (route) =>
    route.request().headers().accept?.includes("text/csv")
      ? route.fulfill({ status: 500, body: "" })
      : route.fallback(),
  );
  await page.getByRole("button", { name: p.export }).click();
  await expect(page.getByText(p.exportFailed)).toBeVisible();
  expect(api).toBeTruthy();
});
