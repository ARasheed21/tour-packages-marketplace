import type { Page } from "@playwright/test";

import { ADMIN, expect, PASSWORD, PROVIDER, signIn, test } from "./support";

/** The two sizes run side by side, so each has a tour of the sample data for itself. */
const TOURS = { desktop: "Old Cairo Food Walk", phone: "Dubai City Highlights" };

/** Opens the booking form with the date at this position in the list. */
async function openForm(traveler: Page, title: string, index: number): Promise<void> {
  await traveler.goto(`/tours?q=${encodeURIComponent(title)}`);
  await traveler.getByRole("main").getByRole("link", { name: title }).click();
  await traveler.getByRole("link", { name: "Request to book" }).click();
  await traveler.getByRole("combobox", { name: "Date" }).selectOption({ index });
}

test("a provider chooses a new policy, and older bookings keep theirs", async ({
  page: traveler,
  newPerson,
}, { project }) => {
  test.setTimeout(180_000);
  const title = TOURS[project.name as keyof typeof TOURS];
  const run = `${project.name}-${Date.now().toString(36)}`;
  const policy = `Small groups ${run}`;
  const terms = traveler.getByRole("region", { name: "Cancellation" });
  const send = traveler.getByRole("button", { name: "Send request" });
  const sent = traveler.getByRole("heading", { name: "Your request is sent" });

  await test.step("an admin adds a policy", async () => {
    const admin = await newPerson();
    await signIn(admin.context(), ADMIN);
    await admin.goto("/admin/cancellation-policies");
    await admin.getByRole("button", { name: "Add a policy" }).click();
    const dialog = admin.getByRole("dialog");
    await dialog.getByLabel("Name").fill(policy);
    await dialog.getByLabel("Description").fill("We buy the food two days ahead.");
    const period = dialog.getByRole("group", { name: "Period 1" });
    await period.getByLabel("Until, hours before").fill("48");
    await dialog.getByLabel("Penalty after that").fill("60");
    await expect(dialog.getByRole("region", { name: "Preview" })).toContainText("60%");
    await dialog.getByRole("button", { name: "Add policy" }).click();
    await expect(dialog).toBeHidden();
    await expect(admin.getByRole("article").filter({ hasText: policy })).toContainText("In use");
  });

  await test.step("a traveler books under the old policy, and opens the form again", async () => {
    await traveler.goto("/register");
    await traveler.getByLabel("Full name").fill(`Omar ${run}`);
    await traveler.getByLabel("Email", { exact: true }).fill(`omar-${run}@example.com`);
    await traveler.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await traveler.getByRole("button", { name: "Create account" }).click();
    await expect(traveler).not.toHaveURL(/register/);
    await openForm(traveler, title, 1);
    await expect(terms).toContainText("Flexible.");
    await send.click();
    await expect(sent).toBeVisible();
    await openForm(traveler, title, 2);
    await expect(terms).toContainText("Flexible.");
  });

  await test.step("the provider chooses the new policy, and the tour stays live", async () => {
    const provider = await newPerson();
    await signIn(provider.context(), PROVIDER);
    await provider.goto("/provider/tours?status=published");
    await provider.getByRole("main").getByRole("link", { name: title, exact: true }).click();
    await provider.getByLabel("Cancellation policy").selectOption({ label: policy });
    await expect(provider.getByRole("status").getByText("Not saved yet.")).toBeVisible();
    await provider.getByRole("button", { name: "Use this policy" }).click();
    await expect(provider.getByText(`New bookings get "${policy}" from now on.`)).toBeVisible();
    await expect(
      provider.getByRole("main").getByText("Live", { exact: true }).first(),
    ).toBeVisible();
  });

  await test.step("the traveler reads the new policy before the request is sent", async () => {
    await send.click();
    await expect(traveler.getByRole("alert")).toContainText("Your request was not sent");
    await expect(terms).toContainText(`${policy}.`);
    await expect(terms).toContainText("(60%)");
    await send.click();
    await expect(sent).toBeVisible();
  });

  await test.step("each booking has the terms it was made with", async () => {
    const seen: string[] = [];
    for (const index of [0, 1]) {
      await traveler.goto("/account/bookings");
      await traveler.getByRole("main").getByRole("link", { name: title }).nth(index).click();
      await expect(terms).toBeVisible();
      const text = (await terms.textContent()) ?? "";
      seen.push(text.includes(policy) ? "new" : text.includes("Flexible.") ? "old" : text);
    }
    expect(seen.sort()).toEqual(["new", "old"]);
  });
});
