import type { Page } from "@playwright/test";

import { expect, PROVIDER, settled, signIn, test } from "./support";

/**
 * The two sizes run side by side, so each has a tour of the sample data for itself, and a feature:
 * the edge keeps the answer to one search for a minute.
 */
const TOURS = {
  desktop: {
    title: "Pyramids and Sphinx Tour",
    feature: "Solo travelers welcome",
    key: "solo_travelers",
  },
  phone: { title: "Nile Cruise from Luxor", feature: "Little walking", key: "little_walking" },
};

/** Ticks features in the panel beside the list, or behind a button on phones. */
async function filterBy(visitor: Page, features: string[], phone: boolean): Promise<void> {
  if (phone) await visitor.getByRole("button", { name: /^Filters/ }).click();
  for (const name of features) await visitor.getByRole("checkbox", { name }).check();
  if (phone) await visitor.getByRole("button", { name: "Show tours" }).click();
}

test("a provider answers features, and a visitor finds the tour by them", async ({
  page: visitor,
  newPerson,
}, { project }) => {
  const { title, feature: second, key } = TOURS[project.name as keyof typeof TOURS];

  await test.step("the provider answers while the tour is live", async () => {
    const provider = await newPerson();
    await signIn(provider.context(), PROVIDER);
    await provider.goto("/provider/tours?status=published");
    await provider.getByRole("main").getByRole("link", { name: title, exact: true }).click();
    const features = provider.getByRole("region", { name: "Features" });
    for (const [feature, answer] of [
      ["Hotel pickup", "Yes"],
      [second, "Yes"],
      ["Pets allowed", "No"],
    ] as const) {
      const choice = features.getByRole("radiogroup", { name: feature });
      await choice.getByRole("radio", { name: answer, exact: true }).check();
    }
    await expect(features.getByText("Not saved yet.")).toBeVisible();
    await features.getByRole("button", { name: "Save features" }).click();
    await expect(features.getByText("Your answers are saved.")).toBeVisible();
    await expect(
      provider.getByRole("main").getByText("Live", { exact: true }).first(),
    ).toBeVisible();
  });

  await test.step("a visitor filters by both and opens the tour", async () => {
    await visitor.goto("/tours");
    await settled(visitor);
    await filterBy(visitor, ["Hotel pickup", second], project.name === "phone");
    await expect(visitor).toHaveURL(new RegExp(`\\?features=hotel_pickup&features=${key}$`));
    await expect(visitor.getByRole("button", { name: `Remove filter: ${second}` })).toBeVisible();
    await visitor.getByRole("main").getByRole("link", { name: title, exact: true }).click();
    const known = visitor.getByRole("region", { name: "Good to know" });
    await expect(known.getByRole("listitem")).toHaveText(["Hotel pickup", second]);
    await expect(visitor.getByText("Pets allowed")).toHaveCount(0);
  });
});
