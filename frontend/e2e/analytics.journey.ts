import { ADMIN, expect, PASSWORD, PROVIDER, signIn, test, TRAVELER } from "./support";

interface Sent {
  events: { name: string; subject_id?: string; props: Record<string, unknown> }[];
}

/** An ordinary browser. The one of the tests says that it is a robot, which is never counted. */
test.use({
  userAgent:
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
});

test("a visit is counted from the search to the request, until the visitor turns it off", async ({
  page,
  newPerson,
}, { project }) => {
  test.setTimeout(120_000);
  await page.addInitScript(() =>
    Object.defineProperty(Navigator.prototype, "webdriver", { get: () => false }),
  );
  const sent: Sent["events"] = [];
  let requests = 0;
  const answers: number[] = [];
  page.on("request", (request) => {
    if (!request.url().endsWith("/api/v1/analytics/events")) return;
    expect(request.headers()).not.toHaveProperty("authorization");
    requests += 1;
    sent.push(...(request.postDataJSON() as Sent).events);
  });
  page.on("response", (response) => {
    if (response.url().endsWith("/api/v1/analytics/events")) answers.push(response.status());
  });

  // Only a list that is really on screen counts, so wait for each. The address changes a moment
  // before the list does, so the second wait is for a text that the first list doesn't have.
  const found = page.getByRole("main").getByRole("status");
  await page.goto("/tours");
  await expect(found.getByText(/^Showing the first \d+ tours$/)).toBeVisible();
  await page.getByLabel("What are you looking for?").fill("valley");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/ask=valley/);
  await expect(found.getByText(/^\d+ tours?$/)).toBeVisible();
  await page
    .getByRole("main")
    .getByRole("link", { name: /valley/i })
    .first()
    .click();
  await page.getByRole("link", { name: "Request to book" }).click();
  await page.getByLabel("Email").fill(TRAVELER);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("main").getByRole("button", { name: "Log in" }).click();
  // Both runs are the same traveler, who can have one waiting request per date.
  const index = project.name === "phone" ? 2 : 1;
  await page.getByRole("combobox", { name: "Date" }).selectOption({ index });
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByRole("heading", { name: "Your request is sent" })).toBeVisible();

  await expect
    .poll(() => sent.map(({ name, props }) => (name === "page_opened" ? props.page : name)).sort())
    .toEqual(
      [
        ...["tours", "tour", "login", "book", "bookings"], // pages
        ...["tours_searched", "tours_searched", "tour_viewed", "sign_in_asked"],
        ...["booking_form_opened", "quote_seen", "booking_sent"],
      ].sort(),
    );
  // The browser tells nothing about answers that come after the page is left.
  await expect.poll(() => answers.length).toBe(requests);
  expect(JSON.stringify(sent)).not.toMatch(/valley|seed-traveler/i);

  await page.goto("/privacy");
  await page.getByRole("switch", { name: "Count my visits" }).click();
  const before = sent.length;
  await page.goto("/tours");
  await expect(page.getByRole("article").first()).toBeVisible();
  await page.goto("/privacy"); // leaving a page sends what is waiting
  await expect(page.getByRole("switch", { name: "Count my visits" })).not.toBeChecked();
  expect(sent.slice(before)).toEqual([]);
  expect(new Set(answers)).toEqual(new Set([204]));

  // The admin sees both sides of the request, and that nothing was thrown away.
  const admin = await newPerson();
  await signIn(admin.context(), ADMIN);
  await expect(async () => {
    await admin.goto("/admin/analytics?tab=health");
    const bookings = admin.getByRole("region", { name: "Bookings, from the server" });
    await expect(bookings.getByRole("row", { name: /^Requests received [1-9]/ })).toBeVisible({
      timeout: 3_000,
    });
  }).toPass({ timeout: 30_000 });
  const website = admin.getByRole("region", { name: "On the website" });
  await expect(website.getByRole("row", { name: /^Requests sent [1-9]/ })).toBeVisible();
  await expect(admin.getByText("Everything that arrived was stored.")).toBeVisible();
});

test("a provider sees how many people looked at their tours, and how far they got", async ({
  page,
  context,
}) => {
  await signIn(context, PROVIDER);
  await page.goto("/provider");
  await page.getByRole("link", { name: "Insights", exact: true }).click();
  const funnel = page.getByRole("region", { name: "How far visits get" });
  await expect(funnel.getByRole("listitem").first()).toHaveText(/Looked at a tour\s*\d+\s*100%/);
  // The numbers of one day, with the keyboard alone.
  const chart = page.getByRole("group", { name: "Visits" });
  await chart.focus();
  await page.keyboard.press("Home");
  await expect(chart).toContainText(/^\d+ on \w{3}, \w{3} \d+, \d{4}$/);
  await page.getByRole("combobox", { name: "Tour" }).selectOption({ index: 1 });
  await expect(page).toHaveURL(/tour=/);
  await expect(funnel.getByRole("listitem")).toHaveCount(5);
  const tours = page.getByRole("region", { name: "Tour by tour" });
  await tours.getByRole("row").nth(1).getByRole("link").click();
  await expect(page).toHaveURL(/\/provider\/tours\//);
});
