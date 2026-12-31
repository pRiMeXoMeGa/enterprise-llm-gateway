import { expect, type Page, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };
import { FakeApi, ORG, RECOVERY } from "./fake-api";
import { codeFor } from "./totp";

const PASSWORD = "correct horse battery staple";
const field = (page: Page, label: string) => page.getByLabel(label, { exact: true });

test("signing up asks the person to check their email", async ({ page }) => {
  const api = new FakeApi();
  await api.install(page);
  await page.goto("/sign-up");
  await expect(page.getByRole("heading", { name: en.signUp.title })).toBeVisible();
  await page.getByRole("button", { name: en.signUp.submit }).click();
  await expect(page.getByText(en.common.required).first()).toBeVisible(); // nothing sent while the form is wrong
  expect(api.calls.some((c) => c.path === "/auth/sign-up")).toBe(false);

  await field(page, en.common.name).fill("Dana Fictional");
  await field(page, en.common.email).fill("dana@northwind.example");
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signUp.submit }).click();
  await expect(page.getByRole("heading", { name: en.signUp.sentTitle })).toBeVisible();
  expect(api.calls.find((c) => c.path === "/auth/sign-up")?.body).toEqual({
    display_name: "Dana Fictional",
    email: "dana@northwind.example",
    password: PASSWORD,
  });
});

test("the link in the email confirms the address, and leaves no token in the address bar", async ({
  page,
}) => {
  await new FakeApi().install(page);
  await page.goto("/verify-email#token=good-link");
  await expect(page.getByRole("heading", { name: en.verifyEmail.doneTitle })).toBeVisible();
  expect(page.url()).not.toContain("good-link");
  await page.getByRole("link", { name: en.verifyEmail.signIn }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
});

test("a wrong password says so, and a right one signs in to the organization", async ({ page }) => {
  await new FakeApi().install(page);
  await page.goto("/sign-in");
  await field(page, en.common.email).fill("dana@northwind.example");
  await field(page, en.common.password).fill("not the password");
  await page.getByRole("button", { name: en.signIn.submit }).click();
  await expect(page.getByRole("alert")).toContainText(en.errors.sign_in_failed);

  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signIn.submit }).click();
  await expect(page).toHaveURL(new RegExp(`/organizations/${ORG.id}$`));
  await expect(page.getByRole("heading", { name: "Hello, Dana Fictional" })).toBeVisible();
});

test("with an app, sign-in asks for the second step and then returns to the page asked for", async ({
  page,
}) => {
  const api = new FakeApi();
  api.hasApp = true;
  await api.install(page);
  await page.goto("/account");
  await expect(page).toHaveURL(/\/sign-in\?return_to=%2Faccount$/);
  await field(page, en.common.email).fill("dana@northwind.example");
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signIn.submit }).click();

  await expect(page.getByRole("heading", { name: en.secondStep.title })).toBeVisible();
  await field(page, en.secondStep.code).fill("000000");
  await page.getByRole("button", { name: en.common.continue }).click();
  await expect(page.getByRole("alert")).toContainText(en.errors.code_wrong);
  await field(page, en.secondStep.code).fill("123456");
  await page.getByRole("button", { name: en.common.continue }).click();
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByRole("heading", { name: en.account.title, level: 1 })).toBeVisible();
});

test("a sign-in link may only lead back into this website", async ({ page }) => {
  await new FakeApi().install(page);
  await page.goto("/sign-in?return_to=https://evil.example/");
  await field(page, en.common.email).fill("dana@northwind.example");
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.signIn.submit }).click();
  await expect(page).toHaveURL(new RegExp(`127\\.0\\.0\\.1:4173/organizations/${ORG.id}$`));
});

test("a forgotten password is replaced from the emailed link", async ({ page }) => {
  const api = new FakeApi();
  await api.install(page);
  await page.goto("/sign-in");
  await page.getByRole("link", { name: en.signIn.forgot }).click();
  await field(page, en.common.email).fill("dana@northwind.example");
  await page.getByRole("button", { name: en.forgot.submit }).click();
  await expect(page.getByRole("heading", { name: en.forgot.sentTitle })).toBeVisible();

  await page.goto("/reset-password#token=good-link");
  await field(page, en.newPassword.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.newPassword.submit }).click();
  await expect(page.getByRole("heading", { name: en.newPassword.doneTitle })).toBeVisible();
  expect(api.calls.find((c) => c.path === "/auth/password/reset")?.body).toEqual({
    token: "good-link",
    password: PASSWORD,
  });
});

test("an old reset link says it no longer works", async ({ page }) => {
  await new FakeApi().install(page);
  await page.goto("/reset-password#token=old-link");
  await field(page, en.newPassword.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.newPassword.submit }).click();
  await expect(page.getByRole("alert")).toContainText(en.errors.link_not_valid);
});

test("the first setup makes a platform owner with an app, recovery codes and an emergency account", async ({
  page,
}) => {
  const api = new FakeApi();
  await api.install(page);
  await page.goto("/setup#token=good-link");
  await expect(
    page.getByRole("heading", { name: en.setup.account.title.replace("{{region}}", en.regions.uae) }),
  ).toBeVisible();
  await field(page, en.common.name).fill("Dana Fictional");
  await field(page, en.common.email).fill("dana@northwind.example");
  await field(page, en.common.password).fill(PASSWORD);
  await page.getByRole("button", { name: en.setup.account.submit }).click();

  await expect(page.getByRole("heading", { name: en.setup.code.title })).toBeVisible();
  await expect(page.getByTestId("app-key")).toHaveText("JBSW Y3DP EHPK 3PXP");
  await field(page, en.setup.code.code).fill("123456");
  await page.getByRole("button", { name: en.common.continue }).click();
  await expect(page.getByRole("heading", { name: en.setup.recovery.title })).toBeVisible();
  for (const code of RECOVERY) await expect(page.getByText(code, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: en.setup.recovery.kept }).click();

  await expect(page.getByRole("heading", { name: en.setup.emergency.title })).toBeVisible();
  await field(page, en.setup.emergency.displayName).fill("Sam Madeup");
  await field(page, en.setup.emergency.email).fill("sam@northwind.example");
  await page.getByRole("button", { name: en.setup.emergency.submit }).click();
  // Inviting another owner needs a fresh code; the change is sent again after it.
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await confirm.getByLabel(en.secondStep.code).fill("123456");
  await confirm.getByRole("button", { name: en.common.continue }).click();
  await expect(page.getByRole("heading", { name: en.setup.emergency.sentTitle })).toBeVisible();
  expect(api.calls.filter((c) => c.path === "/setup/emergency-account")).toHaveLength(2);
  expect(api.calls.filter((c) => c.path === "/me/second-factors" && c.method === "POST")).toHaveLength(1);

  await page.getByRole("button", { name: en.setup.emergency.start }).click();
  await expect(page).toHaveURL(/\/region$/);
  await expect(page.getByText(en.home.finishSetup)).toHaveCount(0);
});

test("an owner whose setup is unfinished is reminded on the start page", async ({ page }) => {
  const api = new FakeApi();
  api.who = "new-owner";
  api.hasApp = true;
  await api.install(page);
  await page.goto("/");
  await expect(page).toHaveURL(/\/region$/);
  await expect(page.getByRole("heading", { name: en.home.finishSetup })).toBeVisible();
});

test("a member who still needs an app adds one before anything else", async ({ page }) => {
  const api = new FakeApi();
  api.who = "member";
  api.needsSecondStep = true;
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  await expect(page).toHaveURL(/\/protect-account$/);
  await field(page, en.setup.code.code).fill("123456");
  await page.getByRole("button", { name: en.common.continue }).click();
  await page.getByRole("button", { name: en.setup.recovery.kept }).click();
  await expect(page).toHaveURL(new RegExp(`/organizations/${ORG.id}$`));
});

test("the menu shows only what the role allows, and the trial notice only to administrators", async ({
  page,
}, info) => {
  const api = new FakeApi();
  api.who = "member";
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  if (info.project.name === "phone") await page.getByRole("button", { name: en.common.showMenu }).click();
  const menu = page.getByRole("navigation", { name: en.frame.mainMenu }).last();
  await expect(menu.getByRole("link", { name: en.menu.playground })).toBeVisible();
  await expect(menu.getByRole("link", { name: en.menu.people })).toHaveCount(0);
  await expect(menu.getByRole("link", { name: en.menu.audit })).toHaveCount(0);
  await expect(page.getByText(en.trial.title)).toHaveCount(0);
  expect(api.calls.some((c) => c.path === "/stand-ins")).toBe(false);
});

test("an administrator sees the stand-ins still in use", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  await expect(page.getByRole("heading", { name: en.trial.title })).toBeVisible();
  await expect(page.getByText(en.trial.local_mailbox)).toBeVisible();
});

test("Ctrl+K finds a page by its name", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  await page.getByRole("heading", { name: "Hello, Dana Fictional" }).waitFor();
  await page.keyboard.press("Control+k");
  await page.getByRole("searchbox", { name: en.frame.search }).fill("aud");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/organizations/${ORG.id}/audit$`));
  await expect(page.getByRole("heading", { name: en.menu.audit })).toBeVisible();
});

test("the search button opens the same search", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto(`/organizations/${ORG.id}`);
  await page.getByRole("button", { name: en.frame.search }).filter({ visible: true }).click();
  await page.getByRole("button", { name: new RegExp(en.frame.myAccount) }).click();
  await expect(page).toHaveURL(/\/account$/);
});

test("the account page lists devices and marks this one", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  api.hasApp = true;
  await api.install(page);
  await page.goto("/account");
  // A table on a computer, a list on a phone: only one of them shows.
  const shown = (text: string) => page.getByText(text, { exact: true }).filter({ visible: true });
  await expect(shown("Firefox on a laptop")).toHaveCount(1);
  await expect(shown(en.account.thisDevice)).toHaveCount(1);
  await expect(shown(en.account.unknownDevice)).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: en.account.signOutDevice, exact: true }).filter({ visible: true }),
  ).toHaveCount(1);
});

test("the made-up right-to-left language turns the page around", async ({ page }) => {
  await new FakeApi().install(page);
  await page.goto("/sign-in?lang=ar-XB");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator("html")).toHaveAttribute("lang", "ar-XB");
  const form = await page.getByRole("button", { name: en.signIn.submit }).boundingBox();
  const badge = await page.getByRole("main").getByText(en.regions.uae).first().boundingBox();
  expect(form && badge && badge.x < form.x + form.width / 2).toBe(true); // the region badge moved to the other side
});

test("the app code helper matches the published example", async () => {
  // RFC 6238 appendix B, SHA-1, 59 seconds: 94287082, of which an app shows the last six digits.
  // The standard's key is the text "12345678901234567890"; apps receive it in base 32.
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...new TextEncoder().encode("12345678901234567890")]
    .map((b) => b.toString(2).padStart(8, "0"))
    .join("");
  const secret = (bits.match(/.{5}/g) ?? []).map((b) => alphabet[Number.parseInt(b, 2)]).join("");
  expect(await codeFor(`otpauth://totp/x?secret=${secret}`, 59_000)).toBe("287082");
});

for (const [path, who] of [
  ["/setup/code", "new-owner"],
  ["/setup/emergency", "new-owner"],
  ["/protect-account", "member"],
  ["/waiting", "member"],
  ["/account", "admin"],
] as const) {
  test(`${path} keeps the person signed in while they use it`, async ({ page }) => {
    const api = new FakeApi();
    api.who = who;
    api.needsSecondStep = path === "/protect-account";
    await page.clock.install();
    await api.install(page);
    await page.goto(path);
    await page.locator("h1").first().waitFor();
    await page.mouse.move(10, 10);
    await page.clock.fastForward("08:01");
    await expect.poll(() => api.calls.filter((c) => c.path === "/auth/refresh").length).toBeGreaterThan(0);
  });
}

test("a change refused because the session ended is sent again after renewing", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto("/account");
  await page.getByRole("heading", { name: en.account.title, level: 1 }).waitFor();
  api.sessionEnded = true; // the next call answers 401 until the session is renewed
  await field(page, en.common.name).fill("Dana Renamed");
  await page.getByRole("button", { name: en.common.save }).click();
  await expect(page.getByRole("status").filter({ hasText: en.account.saved })).toBeVisible();
  expect(api.calls.filter((c) => c.method === "PATCH" && c.path === "/me")).toHaveLength(2);
});

test("when the session cannot be renewed, a change leads to sign-in and back", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  await api.install(page);
  await page.goto("/account");
  await page.getByRole("heading", { name: en.account.title, level: 1 }).waitFor();
  api.who = "nobody";
  await page.getByRole("button", { name: en.common.save }).click();
  await expect(page).toHaveURL(/\/sign-in\?return_to=%2Faccount$/);
});

test("adding a second app asks for a fresh code first, then shows the new key", async ({ page }) => {
  const api = new FakeApi();
  api.who = "admin";
  api.hasApp = true;
  await api.install(page);
  await page.goto("/account");
  await page.getByRole("button", { name: en.account.addApp }).click();
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await confirm.getByLabel(en.secondStep.code).fill("123456");
  await confirm.getByRole("button", { name: en.common.continue }).click();
  await expect(page.getByTestId("app-key")).toHaveText("JBSW Y3DP EHPK 3PXP");
  expect(api.calls.filter((c) => c.method === "POST" && c.path === "/me/second-factors")).toHaveLength(2);
});

test("linking Microsoft asks for a fresh code first, then goes to Microsoft", async ({ page }) => {
  const api = new FakeApi(true);
  api.who = "admin";
  api.hasApp = true;
  await api.install(page);
  await page.goto("/account");
  await page.getByRole("button", { name: en.account.linkMicrosoft }).click();
  const confirm = page.getByRole("dialog", { name: en.account.confirmTitle });
  await confirm.getByLabel(en.secondStep.code).fill("123456");
  await confirm.getByRole("button", { name: en.common.continue }).click();
  await expect(page).toHaveURL(/\/linked-with-microsoft$/);
});

for (const path of ["/verify-email", "/reset-password", "/choose-password", "/invitation", "/setup"]) {
  test(`${path} without a link token says the link does not work`, async ({ page }) => {
    await new FakeApi().install(page);
    await page.goto(path);
    await expect(page.getByRole("alert")).toContainText(en.errors.link_not_valid);
  });
}

test("each place that adds an app shows a QR code to scan, beside the key", async ({ page }) => {
  const qr = page.getByRole("img", { name: en.setup.code.qr });
  const api = new FakeApi();
  api.who = "new-owner";
  await api.install(page);
  await page.goto("/setup/code");
  await expect(qr).toBeVisible();
  await expect(page.getByTestId("app-key")).toBeVisible();

  api.who = "member";
  api.needsSecondStep = true;
  await page.goto("/protect-account");
  await expect(qr).toBeVisible();

  api.who = "admin";
  api.needsSecondStep = false;
  await page.goto("/account");
  await page.getByRole("button", { name: en.account.addApp }).click();
  await expect(qr).toBeVisible();
});
