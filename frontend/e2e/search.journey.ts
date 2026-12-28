import { ADMIN, expect, settled, signIn, test } from "./support";

// backend/scripts/serve_journeys.py saves what an AI would read in the last two.
const ENGLISH = "a family-friendly desert trip under $100 with hotel pickup";
const ARABIC = "رحلة إلى الأقصر لشخصين مع مرشد يتكلم الإنجليزية";
const NOWHERE = "a sushi class in Tokyo";

const FOUND = "Dubai Desert Safari";

test("a sentence becomes filters that can be removed", async ({ page }, { project }) => {
  const main = page.getByRole("main");
  const chip = (name: string) => page.getByRole("button", { name: `Remove filter: ${name}` });
  await page.goto("/");
  await page.getByLabel("What are you looking for?").fill(ENGLISH);
  await page.getByRole("search").getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\/tours\?ask=a\+family/);
  for (const name of ["Up to $100", "Hotel pickup", "Family-friendly", "“desert”"])
    await expect(chip(name)).toBeVisible();
  await expect(main.getByRole("link", { name: FOUND, exact: true })).toBeVisible();
  await expect(page.getByLabel("Sort by")).toHaveValue("best");

  await chip("Up to $100").focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(
    /\/tours\?words=desert&features=hotel_pickup&features=family_friendly$/,
  );
  await expect(chip("Up to $100")).toHaveCount(0);
  await expect(chip("Hotel pickup")).toBeFocused();
  if (project.name === "phone") await expect(page.getByText("Filters (2)")).toBeVisible();

  await page.goBack();
  await expect(chip("Up to $100")).toBeVisible();
  await expect(page.getByLabel("What are you looking for?")).toHaveValue(ENGLISH);
  await main.getByRole("link", { name: FOUND, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: FOUND })).toBeVisible();
});

test("it understands Arabic, and an admin sees what was not found", async ({ page, newPerson }) => {
  const main = page.getByRole("main");
  await page.goto("/tours");
  await settled(page);
  const box = page.getByLabel("What are you looking for?");
  await box.fill(ARABIC);
  await box.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Tours in Luxor" })).toBeVisible();
  for (const name of ["Luxor", "2 travelers", "English-speaking guide"])
    await expect(page.getByRole("button", { name: `Remove filter: ${name}` })).toBeVisible();
  // The one that is confirmed comes first, and the others say that they aren't.
  const cards = main.getByRole("article");
  await expect(cards.first()).toContainText("Valley of the Kings Day Tour");
  await expect(cards.first()).not.toContainText("not confirmed");
  await expect(cards.nth(1)).toContainText("English-speaking guide not confirmed");

  await box.fill(NOWHERE);
  await box.press("Enter");
  await expect(page.getByRole("heading", { name: "No tours match your search" })).toBeVisible();

  const admin = await newPerson();
  await signIn(admin.context(), ADMIN);
  await admin.goto("/admin/search");
  const missed = admin.getByRole("region", { name: "Searches that found nothing" });
  await expect(missed.getByRole("row", { name: new RegExp(NOWHERE, "i") })).toBeVisible();
});
