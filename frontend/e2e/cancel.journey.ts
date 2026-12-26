import type { Page } from "@playwright/test";

import {
  accessibilityProblems,
  expect,
  PASSWORD,
  PROVIDER,
  signIn,
  test,
  tooWide,
} from "./support";

/** The two sizes run side by side, so each has a tour of the sample data for itself. */
const TOURS = {
  desktop: { title: "Dubai Desert Safari", zone: "Asia/Dubai", price: "$75" },
  phone: { title: "Giftun Island Snorkeling", zone: "Africa/Cairo", price: "$45" },
};

/** Asks for one place on the date with this position in the list. */
async function book(traveler: Page, title: string, index: number): Promise<void> {
  await traveler.goto(`/tours?q=${encodeURIComponent(title)}`);
  await traveler.getByRole("main").getByRole("link", { name: title }).click();
  await traveler.getByRole("link", { name: "Request to book" }).click();
  await traveler.getByRole("combobox", { name: "Date" }).selectOption({ index });
}

test("cancelling early is free, and late costs what the traveler was shown", async ({
  page: traveler,
  newPerson,
}, { project }) => {
  test.setTimeout(180_000);
  const { title, zone, price } = TOURS[project.name as keyof typeof TOURS];
  const run = `${project.name}-${Date.now().toString(36)}`;
  // Inside the last 24 hours, when the policy "Flexible" takes the full price.
  const soon = new Date(Date.now() + 10 * 3_600_000);
  const there = (options: Intl.DateTimeFormatOptions, locale: string) =>
    new Intl.DateTimeFormat(locale, { timeZone: zone, ...options }).format(soon);
  const provider = await newPerson();

  await test.step("the provider adds a date that starts in ten hours", async () => {
    await signIn(provider.context(), PROVIDER);
    await provider.goto("/provider/tours?status=published");
    await provider.getByRole("link", { name: `Dates of ${title}` }).click();
    await provider.getByRole("button", { name: "Add a date" }).click();
    await provider
      .getByLabel("Date", { exact: true })
      .fill(there({ year: "numeric", month: "2-digit", day: "2-digit" }, "en-CA"));
    await provider
      .getByLabel("Start time", { exact: true })
      .fill(there({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }, "en-GB"));
    await provider.getByLabel("Places", { exact: true }).fill("7");
    await provider.getByRole("button", { name: "Add date" }).click();
    await expect(provider.getByText("0 of 7 places taken")).toBeVisible();
  });

  await test.step("a traveler asks for a place on that date, and on a later one", async () => {
    await traveler.goto("/register");
    await traveler.getByLabel("Full name").fill(`Lina ${run}`);
    await traveler.getByLabel("Email", { exact: true }).fill(`lina-${run}@example.com`);
    await traveler.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await traveler.getByRole("button", { name: "Create account" }).click();
    await expect(traveler).not.toHaveURL(/register/);

    const send = traveler.getByRole("button", { name: "Send request" });
    const sent = traveler.getByRole("heading", { name: "Your request is sent" });
    const terms = traveler.getByRole("region", { name: "Cancellation" });
    await book(traveler, title, 1);
    await expect(terms).toContainText("(over)");
    await expect(terms).toContainText(`${price} (100%)`);
    await send.click();
    await expect(sent).toBeVisible();
    await book(traveler, title, 3);
    await expect(terms).not.toContainText("(over)");
    await send.click();
    await expect(sent).toBeVisible();
  });

  await test.step("the provider accepts both", async () => {
    for (const left of [1, 0]) {
      await provider.goto("/provider/bookings?status=pending");
      const requests = provider.getByRole("article").filter({ hasText: `Lina ${run}` });
      await requests.first().getByRole("link").first().click();
      await provider.getByRole("button", { name: "Accept" }).click();
      await provider.getByRole("button", { name: "Accept request" }).click();
      await expect(provider.getByRole("button", { name: "Accept" })).toBeHidden();
      await provider.goto("/provider/bookings?status=pending");
      await expect(provider.locator("h1")).toBeVisible();
      await expect(requests).toHaveCount(left);
    }
  });

  await test.step("the traveler cancels the later one for free, the other with the penalty", async () => {
    const penalty = `Penalty under this policy: ${price} (100%). Nothing is charged on this website.`;
    const seen: string[] = [];
    for (let round = 0; round < 2; round++) {
      await traveler.goto("/account/bookings?status=accepted");
      await traveler.getByRole("main").getByRole("link", { name: title }).first().click();
      await traveler.getByRole("button", { name: "Cancel booking" }).click();
      const dialog = traveler.getByRole("dialog");
      const free = dialog.getByText("Cancelling is free now.");
      const costs = dialog.getByText(penalty);
      await expect(free.or(costs)).toBeVisible();
      const late = await costs.isVisible();
      seen.push(late ? "late" : "early");
      await dialog.getByRole("button", { name: "Cancel booking" }).click();
      await expect(traveler.getByText(/^You cancelled this booking\./)).toContainText(
        late ? penalty : "There is no penalty.",
      );
    }
    expect(seen.sort()).toEqual(["early", "late"]);
  });

  await test.step("the provider reads what is due for each", async () => {
    const due: string[] = [];
    for (const index of [0, 1]) {
      await provider.goto("/provider/bookings?status=cancelled");
      await provider
        .getByRole("article")
        .filter({ hasText: `Lina ${run}` })
        .nth(index)
        .getByRole("link")
        .first()
        .click();
      const details = provider.getByRole("region", { name: "Details" });
      await expect(details).toContainText("Cancelled byThe traveler");
      const text = (await details.textContent()) ?? "";
      due.push(
        text.includes("PenaltyNone") ? "None" : text.includes(`${price} (100%)`) ? price : text,
      );
    }
    expect(due.sort()).toEqual([price, "None"].sort());
  });

  await test.step("the provider cancels a third booking, which costs the traveler nothing", async () => {
    await book(traveler, title, 3);
    await traveler.getByRole("button", { name: "Send request" }).click();
    await expect(traveler.getByRole("heading", { name: "Your request is sent" })).toBeVisible();

    await provider.goto("/provider/bookings?status=pending");
    await provider
      .getByRole("article")
      .filter({ hasText: `Lina ${run}` })
      .getByRole("link")
      .first()
      .click();
    await provider.getByRole("button", { name: "Accept" }).click();
    await provider.getByRole("button", { name: "Accept request" }).click();
    await provider.getByRole("button", { name: "Cancel booking" }).click();
    const dialog = provider.getByRole("dialog");
    await dialog.getByLabel("Reason").fill("The guide is ill.");
    expect(await accessibilityProblems(provider)).toEqual([]);
    expect(await tooWide(provider)).toEqual([]);
    await dialog.getByRole("button", { name: "Cancel booking" }).click();
    await expect(provider.getByRole("region", { name: "Details" })).toContainText(
      "Cancelled byThe provider",
    );

    await traveler.goto("/account/bookings?status=cancelled");
    await traveler.getByRole("main").getByRole("link", { name: title }).first().click();
    await expect(traveler.getByText("The guide is ill.")).toBeVisible();
    await expect(traveler.getByText(/cancelled this booking\./)).toContainText(
      "There is no penalty.",
    );
  });
});
