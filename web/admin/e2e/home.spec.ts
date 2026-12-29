import { expect, test } from "@playwright/test";
import en from "../src/locales/en.json" with { type: "json" };

test("the start page opens, in the language and direction of its text", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(en.start.title);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
});

test("the page fits the screen without sideways scrolling", async ({ page }) => {
  await page.goto("/");
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(wide).toBe(false);
});
