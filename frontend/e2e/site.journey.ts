import { gzipSync } from "node:zlib";

import type { Response } from "@playwright/test";

import { expect, settled, signIn, test, TRAVELER } from "./support";

test("every page comes with the security headers", async ({ request }) => {
  for (const path of ["/", "/tours", "/no-such-page"]) {
    const headers = (await request.get(path)).headers();
    const policy = headers["content-security-policy"] ?? "";
    // Scripts: our own, Google's sign-in button and Turnstile, nothing else (no inline code).
    const scripts =
      "script-src 'self' https://accounts.google.com/gsi/client https://challenges.cloudflare.com;";
    for (const rule of [scripts, "object-src 'none'", "frame-ancestors 'none'"])
      expect(policy, path).toContain(rule);
    expect(headers["strict-transport-security"], path).toContain("max-age=31536000");
    expect(headers["x-content-type-options"], path).toBe("nosniff");
    expect(headers["x-frame-options"], path).toBe("DENY");
    expect(headers["referrer-policy"], path).toBe("strict-origin-when-cross-origin");
    expect(headers["permissions-policy"], path).toContain("geolocation=()");
    // A new version has to show up on the next visit.
    expect(headers["cache-control"], path).toContain("max-age=0");
  }
});

test("the API's answers pass through unchanged", async ({ request }) => {
  const missing = await request.get("/api/v1/tours/01a26763-cfcd-7502-80a1-227baac96ac5");
  expect(missing.status()).toBe(404);
  expect(missing.headers()["x-request-id"]).toBeTruthy();
  expect(await missing.json()).toHaveProperty("error.code", "NOT_FOUND");
});

test("only the website's address leads to the API", async ({ request }) => {
  const direct = await request.get("http://127.0.0.1:8010/api/v1/tours");
  expect(direct.status()).toBe(403);
  expect(await direct.json()).toHaveProperty("error.code", "EDGE_REQUIRED");
  // What is not public is a page of the website here, or nothing.
  expect((await request.get("/metrics")).headers()["content-type"]).toContain("text/html");
  const docs = await request.get("/docs");
  expect(await docs.text()).toContain("swagger-ui");
  expect(docs.headers()["content-security-policy"]).toContain("default-src 'none'");
  expect(await (await request.get("/openapi.json")).json()).toHaveProperty("openapi");
});

test("visitors who look around share answers for a minute", async ({ request }, { project }) => {
  const path = `/api/v1/tours?q=shared-${project.name}`; // nobody else asks for this
  const first = await request.get(path);
  expect(first.headers()["x-edge-cache"]).toBe("MISS");
  await expect(async () => {
    expect((await request.get(path)).headers()["x-edge-cache"]).toBe("HIT");
  }).toPass({ timeout: 5000 });
});

test("a registration carries the proof that a person sends it", async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Checked Person");
  await page.getByLabel("Email").fill(`checked-${crypto.randomUUID()}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill("Passw0rd!");
  const sent = page.waitForRequest("**/api/v1/auth/register");
  await page.getByRole("button", { name: "Create account" }).click();
  expect((await sent).headers()["x-human-check"]).toBe("a-person");
  await expect(page.getByRole("heading", { level: 1, name: "My bookings" })).toBeVisible();
});

test("search engines are asked to leave private pages alone", async ({ request }) => {
  const robots = await request.get("/robots.txt");
  expect(robots.headers()["content-type"]).toContain("text/plain");
  expect(await robots.text()).toContain("Disallow: /admin");
});

test("a browser asks again before it uses a script it has kept", async ({ request }) => {
  const script = /\/assets\/[^"]+\.js/.exec(await (await request.get("/")).text())?.[0] ?? "";
  const headers = (await request.get(script)).headers();
  expect(headers["content-type"]).toContain("javascript");
  // A missing file is answered with the start page, which must never be kept as a script.
  expect(headers["cache-control"]).toContain("max-age=0, must-revalidate");
  const again = await request.get(script, { headers: { "If-None-Match": headers["etag"] ?? "" } });
  expect(again.status()).toBe(304);
});

test("the first visit downloads little, and nothing jumps", async ({ page }) => {
  const scripts: Promise<number>[] = [];
  const measure = (response: Response) => {
    if (!response.url().endsWith(".js")) return;
    scripts.push(response.body().then((body) => gzipSync(body).length));
  };
  page.on("response", measure);
  await page.addInitScript(() => {
    const state = window as unknown as { shift: number };
    state.shift = 0;
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries())
        state.shift += (entry as unknown as { value: number }).value;
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto("/");
  await expect(page.getByRole("article").first()).toBeVisible();
  page.off("response", measure);
  const total = (await Promise.all(scripts)).reduce((sum, size) => sum + size, 0);
  // 175 kB on 2026-12-13. Split a page off in src/app/router.tsx before raising this.
  expect(total).toBeGreaterThan(50_000);
  expect(total).toBeLessThan(190_000);
  // Google calls up to 0.1 good.
  for (const path of ["/", "/tours"]) {
    await page.goto(path);
    await expect(page.getByRole("article").first()).toBeVisible();
    await settled(page);
    expect(await page.evaluate(() => (window as unknown as { shift: number }).shift)).toBeLessThan(
      0.1,
    );
  }
});

test("the keyboard alone is enough to log in, move around and log out", async ({ page }, {
  project,
}) => {
  test.skip(project.name === "phone", "phones have no keyboard");
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Log in" }).first()).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();

  await page.goto("/login");
  await expect(page.getByLabel("Email")).toBeFocused();
  await page.keyboard.type(TRAVELER);
  await page.keyboard.press("Tab");
  await page.keyboard.type("Passw0rd!");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "My bookings" })).toBeVisible();

  // Through the account menu. Its button must not take the focus back from the new page.
  const menu = page.getByRole("button", { name: /^Account menu/ });
  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "My bookings" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Notifications" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "My profile" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "My profile" })).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page.locator("[data-page-announcer]")).toHaveText("My profile");

  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "My bookings" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: "Log out" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("link", { name: "Log in" }).first()).toBeVisible();
});

test("a signed-in person stays signed in after a reload", async ({ page, context }) => {
  await signIn(context, TRAVELER);
  await page.goto("/account/profile");
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "My profile" })).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage).length)).toBe(0);
});
