import { defineConfig, devices } from "@playwright/test";

/*
 * Whole journeys in a real browser: the built website behind the real Cloudflare Worker, the real
 * API, and a database made for this. See e2e/README.md.
 */
const ci = Boolean(process.env.CI);
const SITE = "http://localhost:8788";
const API = "http://127.0.0.1:8010";
// The secret is the one in backend/scripts/serve_journeys.py. All tests come from one address, so
// they run without the edge's rate limits, as the API there runs without its own.
const VARS = [
  `API_ORIGIN:${API}`,
  "EDGE_SECRET:only-for-browser-tests-on-this-machine",
  "EDGE_LIMITS:off",
]
  .map((setting) => `--var ${setting}`)
  .join(" ");

// The Worker keeps public answers for a day. Those of an earlier run name tours that went with its
// database, so every run starts with an empty folder for them.
const KEPT = "node_modules/.tmp/journeys-worker";
const FORGET = `node -e "fs.rmSync('${KEPT}', { recursive: true, force: true })"`;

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
      command: `${FORGET} && npm run build && npx wrangler dev --port 8788 --persist-to ${KEPT} ${VARS} --show-interactive-dev-session=false`,
      // Turnstile's test key. The tests answer for Turnstile themselves (e2e/support.ts).
      env: { VITE_TURNSTILE_SITE_KEY: "1x00000000000000000000BB" },
      url: SITE,
      timeout: 120_000,
      // What already runs there could be a preview that uses the live API.
      reuseExistingServer: false,
    },
  ],
});
