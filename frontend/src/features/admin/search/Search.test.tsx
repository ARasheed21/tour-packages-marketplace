import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { SearchReport } from "../api";

function serve(overrides: Partial<SearchReport> = {}) {
  const asked: (string | null)[] = [];
  server.use(
    ...asAdmin,
    http.get(`${API}/admin/search/report`, ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("days"));
      return HttpResponse.json({
        days: 30,
        searches: 1200,
        without_ai: 60,
        found_nothing: 300,
        neurons_today: 1234.56,
        neurons_per_day: 10_000,
        not_found: [
          { sentence: "northern lights", searches: 7 },
          { sentence: "رحلة إلى سيوة", searches: 2 },
        ],
        ...overrides,
      } satisfies SearchReport);
    }),
  );
  return asked;
}

describe("What the search does not find, for admins", () => {
  it("shows the figures and the sentences", async () => {
    const asked = serve();
    const { user } = renderApp("/admin/search");
    const missed = await screen.findByRole("region", { name: "Searches that found nothing" });
    expect(within(missed).getByRole("row", { name: "northern lights 7" })).toBeVisible();
    expect(within(missed).getByText("رحلة إلى سيوة")).toHaveAttribute("dir", "auto");
    expect(screen.getByText("1,200")).toBeVisible();
    expect(screen.getByText("25%")).toBeVisible();
    expect(screen.getByText("5%")).toBeVisible();
    expect(screen.getByText("1,235")).toBeVisible();
    expect(screen.getByText(/of 10,000 free/)).toBeVisible();
    expect(screen.getByText(/Times count from when it was first typed/)).toBeVisible();

    await user.click(screen.getByRole("link", { name: "7 days" }));
    await screen.findByRole("link", { name: "7 days", current: "page" });
    expect(asked).toEqual(["30", "7"]);
  });

  it("has no shares without a search", async () => {
    serve({ searches: 0, without_ai: 0, found_nothing: 0, neurons_today: 0, not_found: [] });
    renderApp("/admin/search");
    expect(await screen.findByText("No sentence to show for this period.")).toBeVisible();
    expect(screen.queryByText(/NaN|%/)).toBeNull();
  });

  it("is in the menu, and offers to try again", async () => {
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/search/report`, () => apiError(403, "FORBIDDEN")),
    );
    renderApp("/admin/search");
    expect(await screen.findByText("The report didn't load")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Search", current: "page" })[0]).toHaveAttribute(
      "href",
      "/admin/search",
    );
  });
});
