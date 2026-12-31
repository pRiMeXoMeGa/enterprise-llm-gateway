import { expect, type Page, test } from "@playwright/test";
import { codeFor } from "../e2e/totp";
import en from "../src/locales/en.json" with { type: "json" };

// Done when: a person goes from an empty copy to a signed-in platform owner, using only the website.
// SETUP_LINK is printed by `docker compose exec control python -m llm_control.setup_link`.
declare const process: { env: Record<string, string | undefined> }; // Node's, without its type package
const SETUP_LINK = process.env.SETUP_LINK ?? "";
const OWNER = { name: "Dana Fictional", email: "made-up-owner@northwind.example" };
const PASSWORD = `made-up ${crypto.randomUUID()}`; // never the same twice, and never kept
const MAILBOX = "http://127.0.0.1:8025/api/v1";
const field = (page: Page, label: string) => page.getByLabel(label, { exact: true });

/** A code from a later 30-second window than `used`: the product accepts each code only once. */
async function freshCode(address: string, used: string): Promise<string> {
  for (;;) {
    const code = await codeFor(address);
    if (code !== used) return code;
    await new Promise((r) => setTimeout(r, 1000));
  }
}

test("an empty copy gets its first platform owner through the website", async ({ page, request }) => {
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
  await page.goto("/sign-in?lang=ar-XB"); // the Arabic font too
  await page.evaluate(() => document.fonts.ready);
  expect(blocked).toEqual([]);
});
