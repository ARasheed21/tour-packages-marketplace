import type { Page } from "@playwright/test";

import { ADMIN, expect, PASSWORD, signIn, test } from "./support";

/** The API tells people a moment later, and the page asks only once a minute. */
async function bellSays(page: Page, name: string): Promise<void> {
  await expect(async () => {
    await page.reload();
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: 30_000 });
}

/**
 * The whole marketplace once, with three people in three browsers: a new provider, an admin and a
 * new traveler. Everything is done on the pages, as they would.
 */
test("a tour from the provider's first visit to the traveler's review", async ({
  page: provider,
  newPerson,
}, { project }) => {
  test.setTimeout(300_000);
  const run = `${project.name} ${Date.now().toString(36)}`;
  const business = `Siwa Trails ${run}`;
  const title = `Salt lakes of Siwa ${run}`;
  const email = (who: string) => `${who}-${run.replace(" ", "-")}@example.com`;
  // The tour starts in Siwa two or three minutes from now, on Cairo's clock: the traveler books
  // before it starts, and the provider completes it once it has.
  const start = new Date(Math.ceil((Date.now() + 150_000) / 60_000) * 60_000);
  const inCairo = (options: Intl.DateTimeFormatOptions, locale = "en-US") =>
    new Intl.DateTimeFormat(locale, { timeZone: "Africa/Cairo", ...options }).format(start);
  const day = inCairo({ year: "numeric", month: "2-digit", day: "2-digit" }, "en-CA");
  const startTime = inCairo({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }, "en-GB");
  const shownStart = `${inCairo({ hour: "numeric", minute: "2-digit" })} (Cairo time)`;

  const admin = await newPerson();
  const traveler = await newPerson();
  const latecomer = await newPerson();

  await test.step("a provider joins", async () => {
    await provider.goto("/register?as=provider");
    await provider.getByLabel("Full name").fill("Salma Trails");
    await provider.getByLabel("Email", { exact: true }).fill(email("salma"));
    await provider.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await provider.getByLabel("Business name").fill(business);
    await provider.getByRole("button", { name: "Create account" }).click();
    await expect(provider).toHaveURL(/\/provider$/);
  });

  await test.step("the admin approves them", async () => {
    await signIn(admin.context(), ADMIN);
    await admin.goto("/admin/providers");
    await admin.getByRole("link", { name: business }).click();
    await admin.getByRole("button", { name: "Approve" }).click();
    await admin.getByRole("button", { name: "Approve provider" }).click();
    await expect(admin.getByRole("button", { name: "Suspend" })).toBeVisible();
  });

  await test.step("the provider makes a tour with a photo and a date", async () => {
    await provider.goto("/provider/tours/new");
    await provider.getByLabel("Name of the tour").fill(title);
    await provider.getByRole("button", { name: "Create draft" }).click();
    await provider.getByLabel("Short description").fill("Swim in salt lakes under palm trees.");
    await provider.getByLabel("Type of tour").selectOption("Adventure");
    await provider.getByLabel("Destination").selectOption("Cairo, Egypt");
    await provider.getByLabel("Full description").fill("A day between lakes, springs and dunes.");
    await provider.getByLabel("Length in days").fill("1");
    await provider.getByLabel("Largest group").fill("6");
    await provider.getByLabel("Meeting point").fill("Siwa market, 8:00");
    await provider.getByLabel("Time zone").selectOption("Africa/Cairo");
    await provider.getByLabel("Price per person, in US dollars").fill("40");
    const photo = await provider.screenshot({ type: "jpeg" });
    await provider
      .getByLabel("Photo files")
      .setInputFiles({ name: "lake.jpg", mimeType: "image/jpeg", buffer: photo });
    await expect(provider.getByText("Everything is there.")).toBeVisible();
    await provider.getByRole("button", { name: "Send for review" }).click();
    await expect(provider.getByRole("button", { name: "Send for review" })).toBeHidden();

    await provider.getByRole("link", { name: "Dates", exact: true }).click();
    await provider.getByLabel("Date", { exact: true }).fill(day);
    await provider.getByLabel("Start time").fill(startTime);
    await provider.getByLabel("Places").fill("6");
    await provider.getByRole("button", { name: "Add date" }).click();
    await expect(provider.getByText("0 of 6 places taken")).toBeVisible();
  });

  await test.step("the admin approves the tour", async () => {
    await admin.goto("/admin/tours?status=pending_review");
    await admin.getByRole("link", { name: title }).click();
    await admin.getByRole("button", { name: "Approve" }).click();
    await admin.getByRole("button", { name: "Approve tour" }).click();
    await expect(admin.getByRole("button", { name: "Feature" })).toBeVisible();
  });

  await test.step("the provider has read about both approvals", async () => {
    await bellSays(provider, "Notifications, 2 unread");
    await provider.getByRole("button", { name: /^Notifications/ }).click();
    await expect(provider.getByRole("menuitem", { name: /Tour published/ })).toBeVisible();
    await provider.getByRole("menuitem", { name: "Mark all as read" }).click();
    await provider.keyboard.press("Escape");
    await expect(
      provider.getByRole("button", { name: "Notifications", exact: true }),
    ).toBeVisible();
  });

  await test.step("a traveler finds it, joins and asks for two places", async () => {
    await traveler.goto("/tours");
    await traveler.getByLabel("What are you looking for?").fill(title);
    await traveler.getByRole("button", { name: "Search" }).click();
    await traveler.getByRole("link", { name: title }).click();
    await expect(traveler.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await traveler
      .getByRole("main")
      .getByRole("link", { name: /book|request/i })
      .first()
      .click();
    // Booking needs an account. Afterwards the form is where they left off.
    await traveler
      .getByRole("main")
      .getByRole("link", { name: /sign up|create/i })
      .click();
    await traveler.getByLabel("Full name").fill("Mona Adel");
    await traveler.getByLabel("Email", { exact: true }).fill(email("mona"));
    await traveler.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await traveler.getByRole("button", { name: "Create account" }).click();
    await expect(traveler.getByRole("heading", { name: "Your trip" })).toBeVisible();
    await traveler.getByLabel("Date").selectOption({ index: 1 });
    await traveler.getByRole("textbox", { name: "Travelers" }).fill("2");
    await traveler.getByRole("button", { name: "Send request" }).click();
    await expect(traveler.getByRole("heading", { name: "Your request is sent" })).toBeVisible();
    await expect(traveler.getByText("$80")).toBeVisible();
    await expect(traveler.getByText(shownStart, { exact: false })).toBeVisible();
  });

  await test.step("the provider hears about it, and accepts", async () => {
    await bellSays(provider, "Notifications, 1 unread");
    await provider.getByRole("button", { name: /^Notifications/ }).click();
    await provider.getByRole("menuitem", { name: /New booking request/ }).click();
    await expect(provider).toHaveURL(/\/provider\/bookings\/[\w-]+$/);
    await expect(provider.getByRole("main")).toContainText(title);
    await expect(provider.getByRole("button", { name: "Accept" })).toBeVisible();
    await expect(provider.getByText(email("mona"))).toBeHidden();
    await provider.getByRole("button", { name: "Accept" }).click();
    await provider.getByLabel("Message to the traveler").fill("See you at the market.");
    await provider.getByRole("button", { name: "Accept request" }).click();
    await expect(provider.getByText(email("mona"))).toBeVisible();
  });

  await test.step("the traveler hears the answer, and reads it", async () => {
    // The page they were on sends them on by itself once there is an answer.
    await traveler.goto("/");
    await bellSays(traveler, "Notifications, 1 unread");
    await traveler.getByRole("button", { name: /^Notifications/ }).click();
    await traveler.getByRole("menuitem", { name: /Booking accepted/ }).click();
    await expect(traveler).toHaveURL(/\/account\/bookings\/[\w-]+$/);
    await expect(
      traveler.getByRole("button", { name: "Notifications", exact: true }),
    ).toBeVisible();
    await expect(traveler.getByText("See you at the market.")).toBeVisible();
  });

  await test.step("a second traveler asks for one place, and the provider accepts", async () => {
    await latecomer.goto("/register");
    await latecomer.getByLabel("Full name").fill("Omar Said");
    await latecomer.getByLabel("Email", { exact: true }).fill(email("omar"));
    await latecomer.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await latecomer.getByRole("button", { name: "Create account" }).click();
    await expect(latecomer).not.toHaveURL(/register/);
    await latecomer.goto(`/tours?q=${encodeURIComponent(title)}`);
    await latecomer.getByRole("link", { name: title }).click();
    await latecomer
      .getByRole("main")
      .getByRole("link", { name: /book|request/i })
      .first()
      .click();
    await latecomer.getByRole("combobox", { name: "Date" }).selectOption({ index: 1 });
    await latecomer.getByRole("textbox", { name: "Travelers" }).fill("1");
    await latecomer.getByRole("button", { name: "Send request" }).click();
    await expect(latecomer.getByRole("heading", { name: "Your request is sent" })).toBeVisible();

    await provider.goto("/provider/bookings?status=pending");
    await provider.getByRole("link", { name: title }).click();
    await provider.getByRole("button", { name: "Accept" }).click();
    await provider.getByRole("button", { name: "Accept request" }).click();
    await expect(provider.getByText(email("omar"))).toBeVisible();
  });

  await test.step("the trip takes place", async () => {
    await provider.waitForTimeout(Math.max(0, start.getTime() - Date.now() + 1_000));
    await provider.goto("/provider/bookings?status=accepted");
    await provider.getByRole("article").filter({ hasText: "Mona Adel" }).getByRole("link").click();
    await expect(provider.getByText(/The tour is under way/)).toBeVisible();
    await expect(provider.getByRole("button", { name: /completed/i })).toBeHidden();
    // The provider can complete it once it has ended, which is too long to wait for. The admin
    // can from the start.
    await admin.goto("/admin/bookings?status=accepted");
    await admin
      .getByRole("article")
      .filter({ hasText: "Mona Adel" })
      .filter({ hasText: title })
      .getByRole("link")
      .click();
    await admin.getByRole("button", { name: "Mark as completed" }).click();
    await admin.getByRole("dialog").getByRole("button", { name: "Mark as completed" }).click();
    await expect(admin.getByRole("button", { name: "Mark as completed" })).toBeHidden();
  });

  await test.step("the second traveler didn't come, objects, and the admin decides", async () => {
    await provider.goto("/provider/bookings?status=accepted");
    await provider.getByRole("article").filter({ hasText: "Omar Said" }).getByRole("link").click();
    await provider.getByRole("button", { name: "Mark no-show" }).click();
    await provider.getByRole("button", { name: "Mark as no-show" }).click();
    await expect(provider.getByText(/The traveler didn't come/)).toBeVisible();

    await latecomer.goto("/account/bookings");
    await latecomer.getByRole("link", { name: title }).click();
    await expect(latecomer.getByText(/says you didn't come/)).toBeVisible();
    await latecomer.getByRole("button", { name: "Report a problem" }).click();
    await latecomer.getByLabel("What went wrong?").fill("I waited at the market from 7:45.");
    await latecomer.getByRole("button", { name: "Send to our team" }).click();
    await expect(latecomer.getByText(/Our team is looking at it/)).toBeVisible();

    await admin.goto("/admin/bookings?held=1");
    // The phone and desktop runs share the database: pick this run's booking by its tour.
    await admin
      .getByRole("article")
      .filter({ hasText: "Omar Said" })
      .filter({ hasText: title })
      .getByRole("link")
      .click();
    await expect(admin.getByText("I waited at the market from 7:45.")).toBeVisible();
    await admin.getByRole("button", { name: "Mark as completed" }).click();
    await admin.getByRole("dialog").getByRole("button", { name: "Mark as completed" }).click();
    await expect(admin.getByText("I waited at the market from 7:45.")).toBeHidden();
  });

  await test.step("the traveler reviews it, and everyone can read that", async () => {
    await traveler.reload();
    const fourStars = traveler.getByRole("radio", { name: /^4 stars/ });
    await traveler.locator("label").filter({ has: fourStars }).click();
    await expect(fourStars).toBeChecked();
    await traveler.getByLabel("Comment").fill("Floating in the salt lake was the best part.");
    await traveler.getByRole("button", { name: "Send review" }).click();
    await expect(traveler.getByRole("button", { name: "Send review" })).toBeHidden();

    const visitor = await newPerson();
    await visitor.goto(`/tours?q=${encodeURIComponent(title)}`);
    await visitor.getByRole("link", { name: title }).click();
    const reviews = visitor.getByRole("region", { name: "Reviews" });
    await expect(reviews).toContainText("Floating in the salt lake");
    await expect(reviews).toContainText("Mona A.");
    // The only date has started, so it can't be booked any more.
    await expect(visitor.getByText("No dates are open right now.")).toBeVisible();
  });

  await test.step("the admin sees who did what", async () => {
    await admin.goto("/admin/audit-log");
    await expect(admin.getByRole("main")).toContainText("Salma Trails");
  });
});
