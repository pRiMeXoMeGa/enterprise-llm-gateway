import { defineConfig, devices } from "@playwright/test";

// The whole product, started with docker compose. A setup link works once, so one browser only.
export default defineConfig({
  testDir: "e2e-product",
  forbidOnly: true,
  workers: 1,
  timeout: 120_000,
  // A click that finds nothing fails after a while, and names its line, instead of waiting to the end.
  use: {
    baseURL: "http://localhost:8080",
    trace: "off",
    screenshot: "off",
    video: "off",
    actionTimeout: 30_000,
  },
  projects: [{ name: "computer", use: { ...devices["Desktop Chrome"] } }],
});
