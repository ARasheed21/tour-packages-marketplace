import type { Page } from "@playwright/test";

import { accessibilityProblems, ADMIN, expect, settled, signIn, test, tooWide } from "./support";

/** The two sizes run side by side, so each has a provider with two paid bookings for itself. */
const SIZES = { desktop: "Desktop", phone: "Phone" };
const PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n",
);

async function looksRight(page: Page): Promise<void> {
  await settled(page);
  expect.soft(await accessibilityProblems(page), page.url()).toEqual([]);
  expect.soft(await tooWide(page), page.url()).toEqual([]);
}

test("an admin pays a provider, who answers on the receipt", async ({ page: admin, newPerson }, {
  project,
}) => {
  test.setTimeout(120_000);
  const business = `Payout Trails ${SIZES[project.name as keyof typeof SIZES]}`;
  const provider = await newPerson();
  await signIn(admin.context(), ADMIN);
  await signIn(provider.context(), `e2e-payout-${project.name}@example.com`);
  const row = admin.getByRole("article").filter({ hasText: business });

  /** Prepares what is chosen, and makes the receipt. */
  const pay = async (reference: string) => {
    await admin.getByRole("button", { name: "Prepare payout" }).click();
    await expect(admin.getByRole("heading", { name: "Draft payout" })).toBeVisible();
    await looksRight(admin);
    await admin.getByLabel("Bank reference").fill(reference);
  };
  const make = admin.getByRole("button", { name: /^Make the receipt/ });

  await test.step("the admin takes one of two bookings", async () => {
    await admin.goto("/admin/payouts");
    // $65 for one and $130 for two, at 50 pounds, minus 10%.
    await expect(row).toContainText(/EGP\s8,775 for 2 bookings/);
    await looksRight(admin);
    await row.getByRole("link").click();
    await admin.getByRole("checkbox", { name: /EGP\s5,850/ }).uncheck();
    await expect(admin.getByText(/^EGP\s2,925$/).last()).toBeVisible();
    await looksRight(admin);
  });

  await test.step("the transfer gets a receipt with the bank's confirmation", async () => {
    await pay("TT-1001");
    await admin.getByRole("button", { name: "Ask Paymob" }).click();
    await expect(admin.getByText(/^Paymob /)).toBeVisible();
    await admin
      .getByLabel("The bank's confirmation")
      .setInputFiles({ name: "transfer.pdf", mimeType: "application/pdf", buffer: PDF });
    await make.click();
    await expect(
      admin.getByRole("heading", { name: /^Payout receipt TEST-PO-\d{4}-\d{4}$/ }),
    ).toBeVisible({ timeout: 40_000 });
    await expect(admin.getByRole("link", { name: "Open the file" })).toBeVisible();
    await looksRight(admin);
  });

  await test.step("the provider reads it and says that it arrived", async () => {
    await provider.goto("/provider/payouts");
    await expect(provider.getByRole("article")).toContainText(/EGP\s2,925 for 1 booking/);
    await looksRight(provider);
    await provider.getByRole("article").getByRole("link").click();
    await expect(provider.getByText("TT-1001")).toBeVisible();
    await expect(provider.getByText("Test. No real money was sent.")).toBeVisible();
    await looksRight(provider);
    // On paper there is the receipt, and nothing of the website around it.
    await provider.emulateMedia({ media: "print" });
    await expect(provider.getByRole("heading", { name: /^Payout receipt/ })).toBeVisible();
    for (const role of ["navigation", "banner", "contentinfo", "button"] as const)
      await expect(provider.getByRole(role).filter({ visible: true })).toHaveCount(0);
    await provider.emulateMedia({ media: "screen" });
    await provider.getByRole("button", { name: "The money arrived" }).click();
    await looksRight(provider);
    await provider.getByRole("button", { name: "Yes, it arrived" }).click();
    await expect(provider.getByText("Arrived", { exact: true }).first()).toBeVisible();
    await looksRight(provider);
  });

  await test.step("the second one has a problem", async () => {
    await admin.goto("/admin/payouts");
    await row.getByRole("link").click();
    await pay("TT-1002");
    await make.click();
    await expect(admin.getByRole("heading", { name: /^Payout receipt/ })).toBeVisible();
    await provider.goto("/provider/payouts");
    await provider.getByRole("article").first().getByRole("link").click();
    await provider.getByRole("button", { name: "Report a problem" }).click();
    await provider.getByLabel("What is wrong?").fill("Nothing arrived.");
    await looksRight(provider);
    await provider.getByRole("button", { name: "Send report" }).click();
    await expect(provider.getByText("Problem reported").first()).toBeVisible();
    await looksRight(provider);
  });

  await test.step("the admin cancels it, and the booking can be paid again", async () => {
    await admin.goto("/admin/payouts?show=attention");
    await row.getByRole("link").click();
    await expect(admin.getByText("Nothing arrived.")).toBeVisible();
    await looksRight(admin);
    await admin.getByRole("button", { name: "Cancel this receipt" }).click();
    await admin.getByLabel("Reason").fill("The bank sent it back.");
    await admin.getByRole("dialog").getByRole("button", { name: "Cancel this receipt" }).click();
    await expect(admin.getByText(/This receipt doesn't count any more/).first()).toBeVisible();
    await looksRight(admin);
    await provider.reload();
    await expect(provider.getByText("The bank sent it back.")).toBeVisible();
    await looksRight(provider);
    await admin.goto("/admin/payouts");
    await expect(row).toContainText(/EGP\s5,850 for 1 booking/);
    await provider.goto("/provider/earnings?state=paid_out");
    await expect(provider.getByRole("article")).toHaveCount(1);
    await expect(provider.getByRole("region", { name: "Balance" })).toContainText(
      /Paid outEGP\s2,925/,
    );
    await looksRight(provider);
  });
});
