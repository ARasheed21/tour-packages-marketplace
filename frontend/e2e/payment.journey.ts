import type { Page } from "@playwright/test";

import {
  accessibilityProblems,
  ADMIN,
  expect,
  PASSWORD,
  settled,
  signIn,
  test,
  tooWide,
} from "./support";

/** The two sizes run side by side, so each has a provider and a tour for itself. */
const SIZES = { desktop: "Desktop", phone: "Phone" };

async function looksRight(page: Page): Promise<void> {
  await settled(page);
  expect.soft(await accessibilityProblems(page), page.url()).toEqual([]);
  expect.soft(await tooWide(page), page.url()).toEqual([]);
}

test("a traveler pays for a booking, and only then it is confirmed", async ({
  page: traveler,
  newPerson,
}, { project }) => {
  test.setTimeout(180_000);
  const size = SIZES[project.name as keyof typeof SIZES];
  const title = `Luxor Felucca ${size}`;
  const run = `${project.name}-${Date.now().toString(36)}`;
  const email = `nour-${run}@example.com`;
  // $130 at the fixed rate of 50 pounds. The space never breaks.
  const pay = traveler.getByRole("button", { name: /^Pay EGP\s6,500$/ });
  const atGateway = traveler.getByRole("heading", { name: "Fake payment page" });
  const admin = await newPerson();
  const provider = await newPerson();

  await test.step("an admin switches on online payments for the provider", async () => {
    await signIn(admin.context(), ADMIN);
    await admin.goto("/admin/providers");
    await admin.getByRole("link", { name: `Paid Trails ${size}` }).click();
    const paidOnline = admin.getByRole("switch", { name: "Travelers pay new bookings online" });
    await expect(paidOnline).not.toBeChecked();
    await paidOnline.click();
    await expect(paidOnline).toBeChecked();
    await expect(paidOnline).toBeEnabled();
    await looksRight(admin);
  });

  await test.step("a traveler asks for two places", async () => {
    await traveler.goto("/register");
    await traveler.getByLabel("Full name").fill(`Nour ${run}`);
    await traveler.getByLabel("Email", { exact: true }).fill(email);
    await traveler.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await traveler.getByRole("button", { name: "Create account" }).click();
    await expect(traveler).not.toHaveURL(/register/);
    await traveler.goto(`/tours?q=${encodeURIComponent(title)}`);
    await traveler.getByRole("main").getByRole("link", { name: title }).click();
    await traveler.getByRole("link", { name: "Request to book" }).click();
    await traveler.getByRole("combobox", { name: "Date" }).selectOption({ index: 2 });
    await traveler.getByRole("textbox", { name: "Travelers" }).fill("2");
    await traveler.getByRole("button", { name: "Send request" }).click();
    await expect(traveler.getByRole("heading", { name: "Your request is sent" })).toBeVisible();
    await looksRight(traveler);
  });

  await test.step("the provider accepts, and doesn't see how to reach them yet", async () => {
    await signIn(provider.context(), `e2e-paid-${project.name}@example.com`);
    await provider.goto("/provider/bookings?status=pending");
    await provider.getByRole("article").getByRole("link").first().click();
    await provider.getByRole("button", { name: "Accept" }).click();
    await provider.getByRole("button", { name: "Accept request" }).click();
    await expect(provider.getByText("Waiting for the payment").first()).toBeVisible();
    await expect(provider.getByText(email)).toBeHidden();
    await looksRight(provider);
  });

  await test.step("the traveler opens the payment page, and the card is declined", async () => {
    await traveler.goto("/account/bookings");
    await traveler.getByRole("main").getByRole("link", { name: title }).first().click();
    const payNow = traveler.getByRole("link", { name: "Pay now" });
    await expect(payNow).toBeVisible();
    await looksRight(traveler);
    await payNow.click();
    await expect(traveler.getByRole("heading", { name: "Pay for your booking" })).toBeVisible();
    await traveler.getByLabel("Phone").fill("+201001234567");
    await looksRight(traveler);
    await pay.click();
    await expect(atGateway).toBeVisible();
    await expect(traveler.getByText("EGP 6,500.00")).toBeVisible();
    await traveler.getByRole("link", { name: "Decline" }).click();
    await expect(traveler.getByText(/The payment didn't go through/)).toBeVisible();
    await looksRight(traveler);
  });

  await test.step("the second try works, although its message got lost", async () => {
    await pay.click();
    await expect(atGateway).toBeVisible();
    await traveler.getByRole("link", { name: "Pay, but lose the message" }).click();
    await expect(traveler.getByText("Paid. Your booking is confirmed.")).toBeVisible();
    await looksRight(traveler);
    await traveler.getByRole("link", { name: "View booking" }).click();
    await expect(traveler.getByText("Confirmed").first()).toBeVisible();
    await expect(traveler.getByRole("main")).toContainText(/EGP\s6,500/);
    await looksRight(traveler);
  });

  await test.step("the provider and the admin see that it is paid", async () => {
    await provider.reload();
    await expect(provider.getByText(email)).toBeVisible();
    await looksRight(provider);

    await admin.goto("/admin/bookings");
    await admin
      .getByRole("article")
      .filter({ hasText: `Nour ${run}` })
      .getByRole("link")
      .first()
      .click();
    await expect(admin.getByRole("main")).toContainText(/EGP\s6,500/);
    await looksRight(admin);
  });

  const online = admin.getByRole("region", { name: "Online payment" });
  const receipt = traveler.getByRole("region", { name: "Payment", exact: true });

  await test.step("the admin gives a part back, which the policy wouldn't", async () => {
    await online.getByRole("button", { name: "Refund" }).click();
    const dialog = admin.getByRole("dialog");
    await dialog.getByLabel("Amount in EGP").fill("500");
    await dialog.getByLabel("Reason").fill("The boat was late last time.");
    await looksRight(admin);
    await dialog.getByRole("button", { name: "Send refund" }).click();
    await expect(dialog).toBeHidden();
    // The page looks again by itself.
    await expect(online).toContainText(/EGP\s500\. Sent/, { timeout: 20_000 });
    await expect(online).toContainText(/Left to refundEGP\s6,000/);
    await looksRight(admin);

    await traveler.reload();
    await expect(receipt).toContainText(/EGP\s500 went back to the card or wallet/);
    await expect(receipt).not.toContainText("late last time");
    await looksRight(traveler);
  });

  await test.step("the provider sees their share, and says where it should go", async () => {
    await provider.getByRole("link", { name: "Earnings" }).first().click();
    // $130 is 6,500 pounds. 500 went back, and 10% of the rest is ours.
    await expect(provider.getByRole("region", { name: "Balance" })).toContainText(
      /UpcomingEGP\s5,400/,
    );
    await provider.getByLabel("Account holder").fill(`Paid Trails ${size}`);
    await provider.getByLabel("Bank", { exact: true }).fill("Banque Misr");
    await provider.getByLabel("IBAN").fill("EG38 0019 0005 0000 0000 2631 8000 2");
    await provider.getByLabel("Your password").fill(PASSWORD);
    await looksRight(provider);
    await provider.getByRole("button", { name: "Save bank account" }).click();
    await expect(provider.getByText("Account ending in 0002")).toBeVisible();
    await looksRight(provider);

    await admin.goto("/admin/providers");
    await admin.getByRole("link", { name: `Paid Trails ${size}` }).click();
    await admin.getByRole("button", { name: "Show the whole account" }).click();
    await expect(admin.getByText("EG380019000500000000263180002")).toBeVisible();
    await looksRight(admin);
  });

  await test.step("the traveler cancels, and the rest goes back as they were told", async () => {
    await traveler.getByRole("button", { name: "Cancel booking" }).click();
    const dialog = traveler.getByRole("dialog");
    await expect(dialog).toContainText("Cancelling is free now.");
    await expect(dialog).toContainText(/EGP\s6,000 goes back to the card or wallet/);
    await looksRight(traveler);
    await dialog.getByRole("button", { name: "Cancel booking" }).click();
    await expect(receipt).toContainText(/EGP\s6,000 went back/, { timeout: 20_000 });
    await looksRight(traveler);
    await provider.reload();
    await expect(provider.getByRole("region", { name: "Balance" })).toContainText(/UpcomingEGP\s0/);
  });

  await test.step("the admin finds it under the refunded payments", async () => {
    await admin.goto("/admin/payments?show=refunded");
    const row = admin.getByRole("article").filter({ hasText: `Nour ${run}` });
    await expect(row).toContainText(/EGP\s6,500 went back/);
    await looksRight(admin);
    await row.getByRole("link").click();
    await expect(online).toContainText(/Left to refundEGP\s0/);
    await expect(online.getByRole("button", { name: "Refund" })).toBeHidden();
    await looksRight(admin);
  });
});
