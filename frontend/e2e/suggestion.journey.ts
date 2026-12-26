import { ADMIN, expect, signIn, test } from "./support";

/** The two sizes run side by side, so each has a provider of its own (serve_journeys.py). */
const SIZES = { desktop: "Desktop", phone: "Phone" };

test("a provider uses one suggested price and dismisses another, and travelers see it", async ({
  page: visitor,
  newPerson,
}, { project }) => {
  const size = SIZES[project.name as keyof typeof SIZES];
  const title = `Karnak Lights ${size}`;
  const provider = await newPerson();
  await signIn(provider.context(), `e2e-suggest-${size.toLowerCase()}@example.com`);
  await provider.goto("/provider/tours?status=published");
  await provider.getByRole("link", { name: `Dates of ${title}` }).click();
  const dates = provider.getByRole("region", { name: "Coming dates" }).getByRole("listitem");
  const busy = dates.filter({ hasText: "9 of 12 places taken" });

  await test.step("the date that sells fast has a suggestion to raise the price, with its reason", async () => {
    await expect(busy).toContainText("Suggested price: $70");
    await busy.getByRole("button", { name: /^Why \$70 on/ }).click();
    await expect(busy.getByText(/9 of 12 places are sold with 2\d days left/)).toBeVisible();
  });

  await test.step("the provider uses it, and it is gone after a reload too", async () => {
    await busy.getByRole("button", { name: /^Use \$70 on/ }).click();
    await expect(busy).toContainText("The price is now $70.");
    await provider.reload();
    await expect(busy).toContainText("$70 per person");
    await expect(busy).toContainText(/No price suggestion\. .*changed/);
  });

  await test.step("the empty date next week has one to lower it, which stays dismissed", async () => {
    const empty = dates.first();
    await expect(empty).toContainText("0 of 12 places taken");
    await expect(empty).toContainText("Suggested price: $60");
    await empty.getByRole("button", { name: /^Why \$60 on/ }).click();
    await empty.getByRole("button", { name: /^Dismiss the suggestion for/ }).click();
    const dialog = provider.getByRole("dialog");
    await dialog.getByLabel(/^Why\?/).selectOption({ label: "The price is too low" });
    await dialog.getByRole("button", { name: "Dismiss" }).click();
    await expect(dialog).toBeHidden();
    await expect(empty).toContainText("No price suggestion.");
    await provider.reload();
    await expect(empty).toContainText("No price suggestion.");
    await expect(empty).toContainText("$65 per person, the tour's price");
  });

  await test.step("a visitor sees the new price on that date only", async () => {
    await visitor.goto(`/tours?q=${encodeURIComponent(title)}`);
    await visitor.getByRole("article").getByRole("link", { name: title }).click();
    await expect(visitor.getByText("From $65 per person")).toBeVisible();
    await expect(
      visitor.getByRole("region", { name: "Choose a date" }).getByText("$70"),
    ).toHaveCount(1);
  });

  await test.step("our team sees what became of the suggestions", async () => {
    const admin = await newPerson();
    await signIn(admin.context(), ADMIN);
    await admin.goto("/admin/pricing");
    await expect(admin.getByRole("row", { name: /^Filling fast [1-9]/ })).toBeVisible();
    await expect(admin.getByRole("row", { name: /^The price is too low [1-9]/ })).toBeVisible();
    // The answers are from today, so what happened next isn't known yet.
    await expect(
      admin.getByRole("row", { name: /^Used, higher price Too few Too few 0 / }),
    ).toBeVisible();
  });
});
