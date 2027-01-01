import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG } from "./fake-api";

// Step 1.14: provider accounts and their secrets, against the fake API. The server's own rules, such as which
// addresses are allowed and how a secret changes, are tested in services/control/tests.
const at = (page: string) => `/organizations/${ORG.id}/${page}`;
const GOOD = "good-made-up-key-ab12";

async function open(page: Page, who: FakeApi["who"] = "admin") {
  const api = new FakeApi();
  api.who = who;
  await api.install(page);
  await page.goto(at("models"));
  return api;
}

async function confirmCode(page: Page) {
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await confirm.getByLabel(en.secondStep.code).fill("123456");
  await confirm.getByRole("button", { name: en.common.continue }).click();
}

async function addAccount(
  page: Page,
  provider: string,
  fields: { name: string; address?: string; secret?: string },
) {
  await page.getByRole("button", { name: en.models.addAccount }).click();
  const dialog = page.getByRole("dialog", { name: en.models.addTitle });
  await dialog.getByRole("radio", { name: provider }).check();
  await dialog.getByLabel(en.common.name, { exact: true }).fill(fields.name);
  if (fields.address !== undefined)
    await dialog.getByLabel(en.models.address, { exact: true }).fill(fields.address);
  if (fields.secret !== undefined)
    await dialog.getByLabel(en.models.secret, { exact: true }).fill(fields.secret);
  await dialog.getByRole("button", { name: en.models.testAndSave }).click();
  return dialog;
}

const row = (page: Page, text: string) => page.getByText(text).filter({ visible: true }).first();

test("an admin adds an OpenAI account, confirms it is them, and sees it working", async ({ page }) => {
  const api = await open(page);
  await expect(page.getByRole("tab", { name: en.models.tabs.accounts })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByText(en.models.noAccounts)).toBeVisible();
  const dialog = await addAccount(page, en.models.providers.openai, {
    name: "OpenAI, UAE",
    address: "https://ae.api.openai.com/v1",
    secret: GOOD,
  });
  await confirmCode(page);
  await expect(dialog).toBeHidden();
  await expect(row(page, "ends in ab12")).toBeVisible();
  await expect(row(page, en.models.states.working)).toBeVisible();
  // The provider's subscription first, then the account, with the address split as the API takes it.
  const posts = api.calls.filter((c) => c.method === "POST" && /\/(subscriptions|accounts)$/.test(c.path));
  expect(posts.map((c) => c.path.split("/").pop())).toEqual(["subscriptions", "accounts", "accounts"]);
  expect(posts[2]?.body).toMatchObject({
    name: "OpenAI, UAE",
    connection_type: "openai",
    sign_in_method: "api_key",
    is_self_hosted: false,
    endpoint_host: "ae.api.openai.com",
    base_path: "/v1",
    secret: GOOD,
  });
  // The secret was typed once and is shown nowhere.
  await expect(page.getByText(GOOD)).toHaveCount(0);
});

test("an account at an address the region does not list is saved but switched off", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  const dialog = await addAccount(page, en.models.providers.openai, {
    name: "OpenAI, worldwide",
    address: "https://api.openai.com/v1",
    secret: GOOD,
  });
  await expect(dialog.getByRole("status")).toHaveText(en.models.savedOff);
  await dialog.getByRole("button", { name: en.common.close }).last().click();
  await expect(row(page, en.models.states.notAllowed)).toBeVisible();
});

test("the test model needs no secret, and providers that come later cannot be chosen", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  await page.getByRole("button", { name: en.models.addAccount }).click();
  const dialog = page.getByRole("dialog", { name: en.models.addTitle });
  for (const later of ["anthropic", "azureFoundry", "bedrock", "sagemaker"] as const)
    await expect(dialog.getByRole("radio", { name: en.models.providers[later] })).toBeDisabled();
  await dialog.getByRole("radio", { name: en.models.providers.testModel }).check();
  await expect(dialog.getByLabel(en.models.address, { exact: true })).toHaveValue(
    "http://test-model:8010/v1",
  );
  await expect(dialog.getByLabel(en.models.secret, { exact: true })).toHaveCount(0);
  await dialog.getByLabel(en.common.name, { exact: true }).fill("Test model");
  await dialog.getByRole("button", { name: en.models.testAndSave }).click();
  await expect(dialog).toBeHidden();
  const made = api.calls.filter((c) => c.method === "POST" && c.path.endsWith("/accounts")).pop();
  expect(made?.body).toMatchObject({
    connection_type: "test_model",
    sign_in_method: "private_network",
    is_self_hosted: true,
    endpoint_host: "test-model:8010",
    plain_http: true,
  });
  expect(made?.body).not.toHaveProperty("secret");
  await expect(row(page, en.models.noKey)).toBeVisible();
});

test("an address inside the network is refused for a provider, with a reason", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  const dialog = await addAccount(page, en.models.providers.openai, {
    name: "Inside",
    address: "http://10.0.0.5/v1",
    secret: GOOD,
  });
  await expect(dialog.getByText(en.models.addressRefused)).toBeVisible();
});

test("a key is never sent without encryption", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  const dialog = await addAccount(page, en.models.providers.openai, {
    name: "Plain",
    address: "http://ae.api.openai.com/v1",
    secret: GOOD,
  });
  await expect(dialog.getByText(en.models.plainRefused)).toBeVisible();
});

test("a secret changes in three moves, and a wrong one leaves the old one in use", async ({ page }) => {
  const api = await open(page);
  api.confirmed = true;
  await addAccount(page, en.models.providers.openai, {
    name: "OpenAI, UAE",
    address: "https://ae.api.openai.com/v1",
    secret: GOOD,
  });
  await page
    .getByRole("button", { name: /OpenAI, UAE/ })
    .filter({ visible: true })
    .click();
  const panel = page.getByRole("region", { name: "Change the OpenAI, UAE secret" });
  for (const move of ["test", "switch", "remove"] as const)
    await expect(panel.getByText(en.models.moves[move].name)).toBeVisible();
  await panel.getByLabel(en.models.newSecret).fill("made-up-wrong-9999");
  await panel.getByRole("button", { name: en.models.testAndSwitch }).click();
  await expect(panel.getByRole("alert")).toHaveText(en.errors.secret_not_working);
  await expect(row(page, "ends in ab12")).toBeVisible();
  await panel.getByLabel(en.models.newSecret).fill("good-made-up-key-cd34");
  await panel.getByRole("button", { name: en.models.testAndSwitch }).click();
  await expect(panel.getByRole("status")).toHaveText(en.models.secretChanged);
  await expect(row(page, "ends in cd34")).toBeVisible();
});

test("an auditor sees the accounts, but cannot add one or change a secret", async ({ page }) => {
  const api = await open(page, "auditor");
  api.org.accounts.push({
    organization_id: ORG.id,
    id: "7d8e9f00-1a2b-4c3d-8e4f-5a6b7c8d9e0f",
    subscription_id: "8e9f0011-2b3c-4d4e-9f50-6b7c8d9e0f1a",
    name: "Our own server",
    connection_type: "openai_compatible",
    sign_in_method: "api_key",
    is_self_hosted: true,
    endpoint_host: "our-server:8000",
    base_path: "/v1",
    owner_id: ORG.id,
    status: "active",
    allowed_here: true,
    current_secret: {
      id: "x",
      last_four: "91cc",
      created_at: "2026-11-30T09:00:00Z",
      rotate_by: "2027-02-28",
      last_test_ok: true,
    },
  });
  await page.reload();
  await expect(row(page, "ends in 91cc")).toBeVisible();
  await expect(page.getByRole("button", { name: en.models.addAccount })).toHaveCount(0);
  await page
    .getByRole("button", { name: /Our own server/ })
    .filter({ visible: true })
    .click();
  await expect(page.getByLabel(en.models.newSecret)).toHaveCount(0);
  await expect(page.getByRole("button", { name: en.models.test })).toHaveCount(0);
});

test("an analyst sees Models, but not the provider accounts", async ({ page }) => {
  await open(page, "analyst");
  await expect(page.getByRole("heading", { name: en.models.title, exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: en.models.tabs.accounts })).toHaveCount(0);
});
