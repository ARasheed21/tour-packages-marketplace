import { AxeBuilder } from "@axe-core/playwright";
import { test as base, type BrowserContext, expect, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8010";
export const PASSWORD = "Passw0rd!";

/** The accounts that backend/scripts/serve_journeys.py makes. */
export const ADMIN = "e2e-admin@example.com";
export const PROVIDER = "seed-provider@example.com";
export const NEW_PROVIDER = "seed-new-provider@example.com";
export const TRAVELER = "seed-traveler@example.com";

/** Signs in without the form, which has its own test. The page picks the session up. */
export async function signIn(context: BrowserContext, email: string): Promise<void> {
  const answer = await context.request.post("/api/v1/auth/login", {
    data: { email, password: PASSWORD },
  });
  expect(answer.status(), `sign in as ${email}`).toBe(200);
}

/** The hosted bucket, the only place besides the website that photos may come from
 * (public/_headers). backend/scripts/serve_journeys.py gives photos the same address. */
const BUCKET = "https://br-small-tooth-bhni2nrh.storage.c-10.eu-central-1.aws.neon.tech";

/** Photos have their hosted address. Here the API on this machine has them. */
async function servePhotos(context: BrowserContext): Promise<void> {
  await context.route(`${BUCKET}/**`, async (route) => {
    const response = await route.fetch({
      url: API + new URL(route.request().url()).pathname,
      // The API closes an idle connection after 5 seconds, sometimes just as this one is reused.
      maxRetries: 2,
    });
    await route.fulfill({ response });
  });
}

/** A photo that is still on its way when a test ends is nobody's problem. */
async function stopServingPhotos(context: BrowserContext): Promise<void> {
  await context.unrouteAll({ behavior: "ignoreErrors" });
}

/**
 * Remembers what goes wrong without being visible: broken scripts, anything the security headers
 * refuse, and answers of the API that mean a bug.
 */
function watch(page: Page, problems: string[]): void {
  page.on("pageerror", (error) => problems.push(`script error: ${error.message}`));
  page.on("console", (message) => {
    // A refused answer, such as "not signed in", is also logged as an error by the browser.
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource"))
      problems.push(`console: ${message.text()}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 500) problems.push(`${response.status()} from ${response.url()}`);
  });
}

interface Fixtures {
  /** What went wrong unseen, for everybody in the test. It fails when there is anything. */
  problems: string[];
  /** Another person, in a browser of their own. */
  newPerson: () => Promise<Page>;
}

export const test = base.extend<Fixtures>({
  problems: [
    async ({ context }, provide) => {
      const problems: string[] = [];
      await prepare(context, problems);
      await provide(problems);
      await stopServingPhotos(context);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
  newPerson: async ({ browser, contextOptions, problems }, provide) => {
    const contexts: BrowserContext[] = [];
    await provide(async () => {
      const context = await browser.newContext(contextOptions);
      contexts.push(context);
      await prepare(context, problems);
      return context.newPage();
    });
    for (const context of contexts) {
      await stopServingPhotos(context);
      await context.close();
    }
  },
});

/** A Turnstile that takes everybody for a person, so that the tests need no outside service. */
async function answerForTurnstile(context: BrowserContext): Promise<void> {
  await context.route("https://challenges.cloudflare.com/**", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: `window.turnstile = {
        render: (_, options) => (setTimeout(options.callback, 0, "a-person"), "widget"),
        remove: () => undefined,
      };`,
    }),
  );
}

async function prepare(context: BrowserContext, problems: string[]): Promise<void> {
  await servePhotos(context);
  await answerForTurnstile(context);
  context.on("page", (page) => watch(page, problems));
}

/** Nothing is loading any more, and the fading in of windows is over. */
export async function settled(page: Page): Promise<void> {
  await expect(page.locator("h1")).toBeVisible();
  await expect(page.locator(".animate-pulse, .animate-spin")).toHaveCount(0);
  await page.evaluate(() =>
    Promise.allSettled(document.getAnimations().map((animation) => animation.finished)),
  );
}

/** What axe finds against WCAG 2.2 A and AA. One line for each element, with the rule. */
export async function accessibilityProblems(page: Page): Promise<string[]> {
  // What happens to be half behind the bar at the bottom would count as too small to tap, though
  // a finger scrolls it free. So the bar stands at the end of the page for the moment.
  const style = await page.addStyleTag({ content: "[data-phone-bar] { position: static }" });
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  await style.evaluate((element) => (element as Element).remove());
  return violations.flatMap(({ id, nodes }) =>
    nodes.map((node) => `${id}: ${node.target.join(" ")} (${node.failureSummary ?? ""})`),
  );
}

/** The elements that stick out of the screen on the right, where nobody sees them. */
export async function tooWide(page: Page): Promise<string[]> {
  return page.evaluate(async () => {
    // An open menu takes its new place a moment after the screen has another size.
    for (let i = 0; i < 2; i++) await new Promise((done) => requestAnimationFrame(done));
    const width = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth <= width) return [];
    const elements = [...document.querySelectorAll("body *")]
      .filter((element) => element.getBoundingClientRect().right > width)
      .map((element) => `${element.tagName}.${element.getAttribute("class")?.slice(0, 60) ?? ""}`);
    return [`${document.documentElement.scrollWidth} pixels wide`, ...elements.slice(0, 5)];
  });
}

export { expect };
