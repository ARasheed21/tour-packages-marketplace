import type { BrowserContext, Page } from "@playwright/test";

import {
  accessibilityProblems,
  ADMIN,
  expect,
  NEW_PROVIDER,
  PROVIDER,
  settled,
  signIn,
  test,
  tooWide,
  TRAVELER,
} from "./support";

/** Every kind of page: no accessibility problem, and nothing wider than the smallest phones. */
async function check(page: Page): Promise<void> {
  await settled(page);
  expect(page.url(), "sent away to log in").not.toContain("/login?next");
  await expect(page.getByText(/didn.t load|couldn.t find/i), page.url()).toHaveCount(0);
  expect.soft(await accessibilityProblems(page), page.url()).toEqual([]);
  // Tablets and small laptops too, where the side menu takes its part of the width.
  const phone = test.info().project.name === "phone";
  const size = page.viewportSize();
  for (const width of phone ? [375, 320] : [1024, 768]) {
    await page.setViewportSize({ width, height: 700 });
    expect.soft(await tooWide(page), `${page.url()} at ${width} pixels`).toEqual([]);
  }
  if (size) await page.setViewportSize(size);
}

interface List {
  items: { id: string; slug?: string; title?: string; status: string }[];
}

/** Signs in, and returns what the API wants to see from then on, with the person's id. */
async function logIn(context: BrowserContext, email: string) {
  const login = await context.request.post("/api/v1/auth/login", {
    data: { email, password: "Passw0rd!" },
  });
  const { access_token, user } = (await login.json()) as {
    access_token: string;
    user: { id: string };
  };
  return { id: user.id, headers: { Authorization: `Bearer ${access_token}` } };
}

/** The sample data has no notifications. The browser is signed in as this person afterwards. */
async function notify(context: BrowserContext, email: string): Promise<void> {
  const admin = await logIn(context, ADMIN);
  const { id } = await logIn(context, email);
  const answer = await context.request.post("/api/v1/admin/notifications", {
    headers: admin.headers,
    data: {
      recipient_id: id,
      type: "announcement",
      data: { title: "Holiday hours", body: "We answer more slowly until January 2. ".repeat(5) },
    },
  });
  expect(answer.status(), "notify").toBe(202);
}

/** Asks the API for the sample data's ids. */
async function ask(context: BrowserContext, email: string, path: string): Promise<List["items"]> {
  const { headers } = await logIn(context, email);
  const answer = await context.request.get(`/api/v1${path}`, { headers });
  expect(answer.status(), path).toBe(200);
  return ((await answer.json()) as List).items;
}

function first(items: List["items"], status?: string): string {
  const found = items.find((item) => !status || item.status === status);
  if (!found) throw new Error(`The sample data has nothing that is ${status ?? "there"}.`);
  return found.id;
}

test("pages for everyone", async ({ page, context }) => {
  for (const path of [
    "/",
    "/tours",
    "/tours?destination=luxor&min_price=10",
    "/tours?q=nothing-like-this",
    "/tours?ask=a+desert+trip+with+hotel+pickup+under+5000+EGP",
    "/tours?ask=nothing-like-this",
    "/login",
    "/register",
    "/register?as=provider",
    "/forgot-password",
    "/reset-password",
    "/privacy",
    "/no-such-page",
  ]) {
    await page.goto(path);
    await check(page);
  }
  const tours = await context.request.get("/api/v1/tours?q=valley");
  await page.goto(`/tours/${first(((await tours.json()) as List).items)}`);
  await check(page);
});

test("pages for travelers", async ({ page, context }) => {
  const bookings = await ask(context, TRAVELER, "/me/bookings");
  const tours = await context.request.get("/api/v1/tours?q=balloon");
  const tour = first(((await tours.json()) as List).items);
  await notify(context, TRAVELER);
  for (const path of [
    "/account/profile",
    "/notifications",
    "/notifications/settings",
    "/account/bookings",
    "/account/bookings?status=cancelled",
    `/account/bookings/${first(bookings, "pending")}/confirmation`,
    ...bookings.map(({ id }) => `/account/bookings/${id}`),
    `/tours/${tour}/any/book`,
    "/admin",
  ]) {
    await page.goto(path);
    await check(page);
  }
});

test("pages for providers", async ({ page, context }) => {
  const tours = await ask(context, PROVIDER, "/provider/tours?limit=50");
  const bookings = await ask(context, PROVIDER, "/provider/bookings");
  for (const path of [
    "/provider",
    "/provider/profile",
    "/provider/tours",
    "/provider/tours/new",
    ...["draft", "pending_review", "rejected", "published"].map(
      (status) => `/provider/tours/${first(tours, status)}`,
    ),
    `/provider/tours/${first(tours, "published")}/dates`,
    "/provider/bookings",
    "/provider/earnings",
    "/provider/earnings?state=ready",
    "/provider/payouts",
    "/provider/insights",
    "/provider/insights?days=90",
    ...["pending", "accepted", "completed"].map(
      (status) => `/provider/bookings/${first(bookings, status)}`,
    ),
  ]) {
    await page.goto(path);
    await check(page);
  }
});

test("pages for a provider who waits for approval", async ({ page, context }) => {
  await signIn(context, NEW_PROVIDER);
  for (const path of ["/provider", "/provider/profile"]) {
    await page.goto(path);
    await check(page);
  }
});

test("pages for admins", async ({ page, context }) => {
  const one = async (list: string) =>
    `/admin/${list}/${first(await ask(context, ADMIN, `/admin/${list}`))}`;
  await notify(context, ADMIN);
  for (const path of [
    "/admin",
    "/admin/providers",
    "/admin/users",
    "/admin/tours",
    "/admin/bookings",
    "/admin/payments",
    "/admin/payments?show=attention",
    "/admin/payouts",
    "/admin/payouts?show=all",
    "/admin/reviews",
    "/admin/categories",
    "/admin/destinations",
    "/admin/cancellation-policies",
    "/admin/notifications",
    "/admin/notifications?tab=events",
    "/admin/notifications?tab=announcement",
    "/admin/analytics",
    "/admin/analytics?days=90",
    "/admin/analytics?tab=traffic",
    "/admin/analytics?tab=demand",
    "/admin/analytics?tab=health",
    "/admin/pricing",
    "/admin/search",
    "/admin/settings",
    "/admin/blocks",
    "/admin/api-keys",
    "/admin/audit-log",
    await one("providers"),
    await one("users"),
    await one("tours"),
    await one("bookings"),
  ]) {
    await page.goto(path);
    await check(page);
  }
});

test("windows over a page", async ({ page, context }, { project }) => {
  const phone = project.name === "phone";
  const tours = await context.request.get("/api/v1/tours?q=valley");
  await page.goto(`/tours/${first(((await tours.json()) as List).items)}`);
  await page.getByRole("button", { name: /^Open photo 1/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await check(page);

  const [tour] = await ask(context, PROVIDER, "/provider/tours?status=draft");
  await page.goto(`/provider/tours/${tour?.id ?? ""}`);
  await page.getByRole("button", { name: "Delete draft" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await check(page);

  await notify(context, ADMIN);
  await page.goto("/admin/notifications");
  await page.getByRole("button", { name: /^Notifications/ }).click();
  await expect(page.getByRole("menuitem", { name: /Holiday hours/ }).first()).toBeVisible();
  await check(page);
  await page.keyboard.press("Escape");
  await page.getByRole("main").getByRole("button", { name: "Announcement" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("Holiday hours");
  await check(page);

  await page.keyboard.press("Escape");
  if (phone) {
    // Every page of the area, from the bar at the bottom.
    await page.getByRole("button", { name: /^More/ }).click();
    await expect(page.getByRole("dialog", { name: "All pages" })).toBeVisible();
    await check(page);
    await page.getByRole("dialog").getByRole("link", { name: "Users" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Users" })).toBeVisible();
    await expect(page.getByRole("dialog")).toBeHidden();
  }

  await page.goto("/admin/cancellation-policies");
  await page.getByRole("button", { name: "Add a policy" }).click();
  await expect(page.getByRole("dialog")).toContainText("What travelers will read");
  await check(page);

  await page.goto("/tours");
  await settled(page);
  if (phone) {
    await page.getByRole("button", { name: "Filters" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await check(page);
    await page.getByRole("button", { name: "Close filters" }).click();
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
  } else {
    await page.getByRole("button", { name: /^Account menu/ }).click();
    await expect(page.getByRole("menu")).toBeVisible();
  }
  await check(page);
});
