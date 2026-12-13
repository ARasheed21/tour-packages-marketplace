import { defineConfig, devices } from "@playwright/test";

/*
 * Whole journeys in a real browser: the built website behind the real Cloudflare Worker, the real
 * API, and a database made for this. See e2e/README.md.
 */
const ci = Boolean(process.env.CI);
const SITE = "http://localhost:8788";
const API = "http://127.0.0.1:8010";

// Locally the installed Chrome, so there is no browser to download. Or PW_CHANNEL=msedge.
const channel = ci ? undefined : (process.env.PW_CHANNEL ?? "chrome");

export default defineConfig({
  testDir: "e2e",
  testMatch: "*.journey.ts",
  fullyParallel: true,
  forbidOnly: ci,
  workers: 2,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: ci ? [["github"], ["list"]] : "list",
  outputDir: "node_modules/.tmp/journeys",
  use: {
    baseURL: SITE,
    channel,
    locale: "en-US",
    // Far from UTC, so a tour date that is shown in local time would be a day off.
    timezoneId: "America/Los_Angeles",
    actionTimeout: 15_000,
    trace: "off",
    screenshot: "off",
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1280, height: 800 } } },
    { name: "phone", use: { ...devices["Pixel 7"], channel } },
  ],
  webServer: [
    {
      command: "uv run python scripts/serve_journeys.py",
      cwd: "../backend",
      url: `${API}/ready`,
      timeout: 120_000,
      reuseExistingServer: !ci,
    },
    {
      command: `npm run build && npx wrangler dev --port 8788 --var API_ORIGIN:${API} --show-interactive-dev-session=false`,
      url: SITE,
      timeout: 120_000,
      // What already runs there could be a preview that uses the live API.
      reuseExistingServer: false,
    },
  ],
});
