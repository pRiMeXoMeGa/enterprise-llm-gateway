import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG, USER } from "./fake-api";
import { FAKE } from "./fake-org";

// Step 1.15: the model catalog, connecting a model, its abilities, its state and its price, against the fake API.
// The server's own rules, such as who may approve a price and which models an organization may use, are tested
// in services/control/tests.
const c = en.models.catalog;
const at = (page: string) => `/organizations/${ORG.id}/${page}`;

function withTestAccount(api: FakeApi, connection_type = "test_model") {
  const subscription = {
    organization_id: ORG.id,
    id: crypto.randomUUID(),
    provider_id: api.org.providers[0]?.id,
  };
  api.org.subscriptions.push(subscription);
  api.org.accounts.push({
    organization_id: ORG.id,
    id: crypto.randomUUID(),
    subscription_id: subscription.id,
    name: "Test model",
    connection_type,
    sign_in_method: "private_network",
    is_self_hosted: true,
    plain_http: true,
    endpoint_host: "test-model",
    base_path: "/v1",
    status: "active",
    allowed_here: true,
    current_secret: null,
  });
}

async function open(page: Page, who: FakeApi["who"], path = "models", connection = "test_model") {
  const api = new FakeApi();
  api.who = who;
  api.confirmed = true;
  withTestAccount(api, connection);
  await api.install(page);
  return {
    api,
    go: async (to = path) => {
      await page.goto(at(to));
    },
  };
}

const found = (page: Page, name: string) => page.getByRole("radio", { name: new RegExp(`^${name}`) });

test("an admin connects a model the company may use, and it waits for a price", async ({ page }) => {
  const { api, go } = await open(page, "admin");
  await go();
  await page.getByRole("tab", { name: en.models.tabs.models }).click();
  await expect(page.getByText(c.noModels)).toBeVisible();
  await page.getByRole("link", { name: c.addModel }).click();
  await expect(page.getByRole("heading", { name: c.addTitle })).toBeVisible();
  // What the account offers, each with what may be done with it.
  await expect(page.getByText(c.foundCount_other.replace("{{count}}", "4"))).toBeVisible();
  const list = page.getByRole("group");
  await expect(list.getByText(c.found.ready).first()).toBeVisible();
  await expect(list.getByText(c.found.new, { exact: true })).toBeVisible();
  await expect(list.getByText(c.found.not_allowed)).toBeVisible();

  await found(page, "test-chat").check();
  await page.getByRole("button", { name: c.testNow }).click();
  await expect(page.getByText(c.tried.split("{{")[0] ?? "")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: c.abilities.chat })).toBeVisible();
  // An admin sets no price: a finance admin does, and someone else approves it.
  await expect(page.getByText(c.priceByFinance)).toBeVisible();
  await page.getByRole("checkbox", { name: "Customer help" }).check();
  await page.getByRole("button", { name: c.addAsPreview }).click();
  await expect(page.getByRole("status")).toHaveText(c.addedWaiting);

  const posts = api.calls
    .filter((x) => x.method === "POST")
    .map((x) => x.path.replace(/.*\/organizations\/[^/]+/, ""));
  expect(posts.filter((p) => p !== "/me/confirm")).toEqual([
    expect.stringMatching(/^\/accounts\/.+\/discover$/),
    "/deployments",
    expect.stringMatching(/^\/deployments\/.+\/ability-tests$/),
    `/projects/${FAKE.help}/models`,
  ]);
  expect(api.calls.some((x) => x.method === "PATCH")).toBe(false);

  await page.getByRole("link", { name: en.common.close }).click();
  await page.getByRole("tab", { name: en.models.tabs.models }).click();
  await expect(page.getByText(c.states.needsPrice).filter({ visible: true })).toBeVisible();
});

test("a model of an Anthropic account is connected in Anthropic's format, and waits for its ability test", async ({
  page,
}) => {
  const { api, go } = await open(page, "admin", "models", "anthropic");
  await go();
  await page.getByRole("tab", { name: en.models.tabs.models }).click();
  await page.getByRole("link", { name: c.addModel }).click();
  await found(page, "test-chat").check();
  await expect(page.getByLabel(c.format)).toHaveCount(0); // nothing to choose: Claude speaks one format
  await page.getByRole("button", { name: c.testNow }).click();
  await expect(page.getByText(c.notTestedYet)).toBeVisible();
  const made = api.calls.find((x) => x.method === "POST" && x.path.endsWith("/deployments"));
  expect((made?.body as { accepts_formats?: string[] } | undefined)?.accepts_formats).toEqual(["messages"]);
  await page.getByRole("button", { name: c.addAsPreview }).click();
  await expect(page.getByRole("status")).toHaveText(c.addedWaiting);
});

test("on Microsoft Foundry, the person chooses the maker, and the model is connected in its format", async ({
  page,
}) => {
  const { api, go } = await open(page, "admin", "models", "azure_foundry");
  await go();
  await page.getByRole("tab", { name: en.models.tabs.models }).click();
  await page.getByRole("link", { name: c.addModel }).click();
  await found(page, "test-chat").check();
  await expect(page.getByLabel(c.format)).toHaveValue("openai"); // the name is not Claude's
  await page.getByLabel(c.format).selectOption("anthropic");
  await page.getByRole("button", { name: c.testNow }).click();
  await expect(page.getByText(c.notTestedYet)).toBeVisible();
  const made = api.calls.find((x) => x.method === "POST" && x.path.endsWith("/deployments"));
  expect((made?.body as { accepts_formats?: string[] } | undefined)?.accepts_formats).toEqual(["messages"]);
});

test("a finance admin approves a price someone else proposed, but never their own", async ({ page }) => {
  const { api, go } = await open(page, "finance");
  const theirs = api.org.models.connect("test-chat", "waiting", FAKE.omar);
  const mine = api.org.models.connect("test-embed", "waiting", USER.id);
  await go(`models/${String(theirs.id)}`);
  await expect(page.getByText(c.waitingPrice)).toBeVisible();
  await page.getByRole("button", { name: c.approve }).click();
  await expect(page.getByText("$2.00 in, $10.00 out").first()).toBeVisible();
  await expect(page.getByText(c.waitingPrice)).toBeHidden();

  await go(`models/${String(mine.id)}`);
  await expect(page.getByText(c.waitingPrice)).toBeVisible();
  await expect(page.getByText(c.ownProposal)).toBeVisible();
  await expect(page.getByRole("button", { name: c.approve })).toHaveCount(0);
});

test("a finance admin proposes a price on a model's page, and it waits for a second person", async ({
  page,
}) => {
  const { api, go } = await open(page, "finance");
  const d = api.org.models.connect("test-chat", "waiting");
  await go(`models/${String(d.id)}`);
  await expect(page.getByText(c.noPrice)).toBeVisible();
  await page.getByLabel(c.priceInput, { exact: true }).fill("0.10");
  await page.getByLabel(c.priceOutput, { exact: true }).fill("0.40");
  await page.getByRole("radio", { name: c.bases.internal_rate }).check();
  await page.getByLabel(c.priceSource, { exact: true }).fill("Our rate card, December");
  await page.getByRole("button", { name: c.propose }).click();
  await expect(page.getByText(c.waitingPrice)).toBeVisible();
  await expect(page.getByText(c.ownProposal)).toBeVisible();
  const sent = api.calls.find((x) => x.method === "POST" && x.path.endsWith("/prices"));
  expect(sent?.body).toEqual({
    model_id: d.model_id,
    source: "Our rate card, December",
    basis: "internal_rate",
    lines: [
      { unit: "input_token", usd_per_million: "0.10" },
      { unit: "output_token", usd_per_million: "0.40" },
    ],
  });
});

test("a model's page shows what it can do, and its state changes only with a price", async ({ page }) => {
  const { api, go } = await open(page, "admin");
  const d = api.org.models.connect("test-chat", "waiting");
  await go(`models/${String(d.id)}`);
  // A table on a computer, a list on a phone.
  const shown = (text: string) => page.getByText(text, { exact: true }).filter({ visible: true }).first();
  await expect(shown(c.abilities.chat)).toBeVisible();
  await expect(shown(c.results.works)).toBeVisible();
  await expect(shown("First words after 0.4 s")).toBeVisible();
  await expect(shown(c.planned)).toBeVisible();
  await expect(shown("32,000 tokens")).toBeVisible();

  // Without an approved price the model cannot be used.
  await page.getByRole("radio", { name: new RegExp(c.stateChoices.enabled.name) }).check();
  await page.getByRole("button", { name: en.common.save }).click();
  await expect(page.getByText(en.errors.needs_price)).toBeVisible();

  api.org.models.prices.push({
    id: crypto.randomUUID(),
    model_id: d.model_id,
    organization_id: ORG.id,
    status: "approved",
    valid_during: { from: "2026-12-01T00:00:00Z", until: null },
    lines: [{ unit: "input_token", from_input_tokens: 0, usd_per_million: "2.00000000" }],
  });
  await page.reload();
  await page.getByRole("radio", { name: new RegExp(c.stateChoices.disabled.name) }).check();
  await page.getByRole("button", { name: en.common.save }).click();
  await expect(page.getByRole("button", { name: en.common.save })).toBeDisabled();
  expect(api.calls.filter((x) => x.method === "PATCH").at(-1)?.body).toEqual({ status: "disabled" });

  // A project may use it, and stop again.
  await page.getByLabel(c.allowProject).selectOption({ label: "Legal portal" });
  await page.getByRole("button", { name: c.allow, exact: true }).click();
  await expect(shown("Legal portal")).toBeVisible();
  await page.getByRole("button", { name: c.remove }).filter({ visible: true }).click();
  await expect(page.getByText(c.noProjects)).toBeVisible();
});

test("the platform owner adds a new model to the catalog and lets the company use it", async ({ page }) => {
  const { api, go } = await open(page, "owner");
  const r = en.regionModels;
  await page.goto("/region/regionModels");
  await expect(page.getByRole("heading", { name: en.menu.regionModels })).toBeVisible();
  await expect(page.getByText("test-chat", { exact: true }).filter({ visible: true }).first()).toBeVisible();
  const form = page.getByRole("heading", { name: r.add }).locator("..");
  await form.getByLabel(r.name, { exact: true }).fill("made-up-new");
  await form.getByLabel(r.madeBy, { exact: true }).fill("Test model");
  await form.getByRole("button", { name: r.addButton }).click();
  await expect(
    page.getByText("made-up-new", { exact: true }).filter({ visible: true }).first(),
  ).toBeVisible();
  expect(api.org.models.model("made-up-new")).toMatchObject({ kind: "chat", made_by: "Test model" });

  // The company may use it, and test-small too; what it could use before stays.
  await page.getByRole("checkbox", { name: "made-up-new" }).check();
  await page.getByRole("checkbox", { name: "test-small" }).check();
  await page.getByRole("button", { name: en.common.save }).click();
  await expect(page.getByRole("status")).toHaveText(r.saved);
  expect(api.org.models.allowed.size).toBe(4);

  await go("models/add");
  await expect(found(page, "made-up-new")).toHaveAccessibleName(new RegExp(c.found.ready));
  await expect(found(page, "test-small")).toHaveAccessibleName(new RegExp(c.found.ready));
});

test("a company admin is told who adds a new model; a platform owner is shown where", async ({ page }) => {
  const { go } = await open(page, "admin");
  await go("models/add");
  await found(page, "made-up-new").check();
  await expect(page.getByText(c.newText)).toBeVisible();
  await expect(page.getByRole("link", { name: c.openRegionModels })).toHaveCount(0);
  await found(page, "test-small").check();
  await expect(page.getByText(c.notAllowedText)).toBeVisible();

  const owner = await open(page, "owner");
  await owner.go("models/add");
  await found(page, "made-up-new").check();
  await page.getByRole("link", { name: c.openRegionModels }).click();
  await expect(page.getByRole("heading", { name: en.menu.regionModels })).toBeVisible();
});

test("a developer sees the models but cannot add one or change its state", async ({ page }) => {
  const { api, go } = await open(page, "member");
  const d = api.org.models.connect("test-chat", "waiting");
  await go();
  await expect(page.getByRole("tab", { name: en.models.tabs.accounts })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "test-chat" }).filter({ visible: true })).toBeVisible();
  await expect(page.getByRole("link", { name: c.addModel })).toHaveCount(0);
  await go(`models/${String(d.id)}`);
  await expect(page.getByRole("button", { name: c.testAgain })).toHaveCount(0);
  await expect(page.getByRole("button", { name: en.common.save })).toHaveCount(0);
  await go("models/add");
  await expect(page.getByText(en.errors.not_allowed)).toBeVisible();
});
