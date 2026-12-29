import { expect, test } from "./support";

test("a page that breaks says so to the person and to our API", async ({ page, problems }) => {
  await page.goto("/tours");
  const tour = page.getByRole("main").getByRole("article").first().getByRole("link").first();
  await expect(tour).toBeVisible();

  // An answer the page can't handle, as after a mistake in the API.
  await page.route(/\/api\/v1\/tours\/[0-9a-f-]{36}$/, (route) =>
    route.fulfill({ json: { id: "not a tour" }, headers: { "X-Request-ID": "req_broken" } }),
  );
  const reported = page.waitForResponse("**/api/v1/website-errors");
  await tour.click();
  await expect(page.getByRole("heading", { name: "This page didn't load" })).toBeVisible();

  const answer = await reported;
  expect(answer.status()).toBe(204);
  expect(answer.request().headers()).not.toHaveProperty("authorization");
  expect(answer.request().postDataJSON()).toEqual({
    kind: "page",
    name: "TypeError",
    page: "/tours/:tourId/:slug?",
    version: "dev",
    place: expect.stringMatching(/^\/assets\/[\w.-]+\.js:\d+:\d+$/) as unknown,
    request_id: expect.stringMatching(/^[\w.-]+$/) as unknown,
  });

  // The broken page also shows in the browser's console, where the other journeys allow nothing.
  expect(problems.filter((problem) => !problem.includes("TypeError"))).toEqual([]);
  problems.length = 0;
});
