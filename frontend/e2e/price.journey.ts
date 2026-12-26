import { expect, PASSWORD, PROVIDER, signIn, test } from "./support";

/** The two sizes run side by side, so each has a tour of the sample data for itself. */
const TOURS = {
  desktop: { title: "Red Sea Diving Week", price: "$690", higher: "725.50", total: "$1,451" },
  phone: { title: "Hot Air Balloon over Luxor", price: "$110", higher: "125.50", total: "$251" },
};

test("a provider prices one date higher, and a traveler books it at that price", async ({
  page: traveler,
  newPerson,
}, { project }) => {
  test.setTimeout(120_000);
  const { title, price, higher, total } = TOURS[project.name as keyof typeof TOURS];
  const each = "$" + higher;
  const run = `${project.name}-${Date.now().toString(36)}`;

  await test.step("the provider gives the first date a price of its own", async () => {
    const provider = await newPerson();
    await signIn(provider.context(), PROVIDER);
    await provider.goto("/provider/tours?status=published");
    await provider.getByRole("link", { name: `Dates of ${title}` }).click();
    const dates = provider.getByRole("region", { name: "Coming dates" }).getByRole("listitem");
    await expect(dates.first()).toContainText(`${price} per person, the tour's price`);
    const first = dates.first();
    await first.getByRole("button", { name: /^Change \w{3}, / }).click();
    await first.getByRole("button", { name: /^Change price of/ }).click();
    const dialog = provider.getByRole("dialog");
    await dialog.getByLabel("Price per person").fill(higher);
    await dialog.getByRole("button", { name: "Save price" }).click();
    await expect(dialog).toBeHidden();
    await expect(dates.first()).toContainText(`${each} per person`);
    await expect(dates.nth(1)).toContainText("the tour's price");
  });

  await test.step("a traveler sees both prices on the tour's page", async () => {
    await traveler.goto("/register");
    await traveler.getByLabel("Full name").fill(`Salma ${run}`);
    await traveler.getByLabel("Email", { exact: true }).fill(`salma-${run}@example.com`);
    await traveler.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await traveler.getByRole("button", { name: "Create account" }).click();
    await expect(traveler).not.toHaveURL(/register/);
    await traveler.goto(`/tours?q=${encodeURIComponent(title)}`);
    const card = traveler.getByRole("article").filter({ hasText: title });
    await expect(card).toContainText(`From ${price} per person`);
    await card.getByRole("link", { name: title }).click();
    await expect(traveler.getByText(`From ${price} per person`)).toBeVisible();
    await expect(traveler.getByRole("region", { name: "Choose a date" })).toContainText(each);
  });

  await test.step("the total follows the date, and the booking keeps the price", async () => {
    await traveler.getByRole("link", { name: "Request to book" }).click();
    const summary = traveler.getByRole("complementary", { name: "Summary" });
    // The first date was chosen on the tour's page already.
    await expect(summary).toContainText(each);
    await traveler.getByRole("button", { name: "One more traveler" }).click();
    await traveler.getByRole("combobox", { name: "Date" }).selectOption({ index: 1 });
    await expect(summary).toContainText(`2 travelers, ${each} each`);
    await expect(summary).toContainText(`Total${total}`);
    await traveler.getByRole("button", { name: "Send request" }).click();
    await expect(traveler.getByRole("heading", { name: "Your request is sent" })).toBeVisible();
    await traveler.goto("/account/bookings");
    await traveler.getByRole("main").getByRole("link", { name: title }).click();
    await expect(traveler.getByRole("main")).toContainText(total);
  });
});
