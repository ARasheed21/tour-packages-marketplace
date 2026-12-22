import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import catalog from "../../../../../docs/analytics/catalog.json";

import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { AnalyticsHealth } from "../api";
import { EVENT_LABEL } from "./labels";

const period = {
  first_day: "2026-11-23",
  last_day: "2026-12-22",
  counting_since: "2026-12-22",
  updated_at: null,
};

function makeHealth(overrides: Partial<AnalyticsHealth> = {}): AnalyticsHealth {
  return {
    collecting: true,
    first_day: "2026-12-21",
    last_day: "2026-12-22",
    events: [
      { name: "tour_viewed", source: "web", events: 1200, visits: 800 },
      { name: "booking_sent", source: "web", events: 7, visits: 7 },
      { name: "booking_requested", source: "server", events: 10, visits: 0 },
    ],
    days: [
      { day: "2026-12-21", web: 1000, server: 4, dropped: 0 },
      { day: "2026-12-22", web: 207, server: 6, dropped: 5 },
    ],
    drops: [{ source: "web", reason: "bot", events: 5 }],
    cross_checks: [
      { web_event: "booking_sent", server_event: "booking_requested", web: 7, server: 10 },
    ],
    web_events_with_country: 1207,
    stored_events: 5000,
    max_stored_events: 600_000,
    storage_bytes: 3_145_728,
    totals_updated_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
    ...overrides,
  };
}

function serve(health: AnalyticsHealth) {
  const asked: (string | null)[] = [];
  server.use(
    ...asAdmin,
    http.get(`${API}/admin/analytics/health`, ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("days"));
      return HttpResponse.json(health);
    }),
  );
  return asked;
}

describe("Whether counting works, for admins", () => {
  it("shows what was counted, what wasn't and how much browsers report", async () => {
    const asked = serve(makeHealth());
    const { user } = renderApp("/admin/analytics?tab=health");
    const website = await screen.findByRole("region", { name: "On the website" });
    expect(within(website).getByRole("row", { name: "Tours looked at 1,200 800" })).toBeVisible();
    const bookings = screen.getByRole("region", { name: "Bookings, from the server" });
    expect(within(bookings).getByRole("row", { name: "Requests received 10" })).toBeVisible();
    const dropped = screen.getByRole("region", { name: "Not stored" });
    expect(within(dropped).getByRole("row", { name: /^Robots.* 5$/ })).toBeVisible();
    expect(screen.getByText(/browsers reported 7 of them \(70%\)/)).toBeInTheDocument();
    expect(screen.getByText("3 MB")).toBeInTheDocument();
    expect(screen.getByText("2 hours ago")).toBeInTheDocument();
    const days = within(screen.getByRole("region", { name: "Day by day" })).getAllByRole("row");
    expect(days[1]).toHaveTextContent("Dec 22, 2026207"); // the newest first

    await user.click(screen.getByRole("link", { name: "7 days" }));
    await screen.findByRole("link", { name: "7 days", current: "page" });
    expect(asked).toEqual(["30", "7"]);
  });

  it("says when counting is off, and when there is nothing yet", async () => {
    serve(
      makeHealth({
        collecting: false,
        events: [],
        drops: [],
        cross_checks: [{ web_event: "a", server_event: "b", web: 0, server: 0 }],
        totals_updated_at: null,
      }),
    );
    renderApp("/admin/analytics?tab=health");
    expect(await screen.findByRole("alert")).toHaveTextContent("Counting is switched off");
    expect(screen.getByText(/nothing to compare yet/)).toBeInTheDocument();
    expect(screen.getByText("Everything that arrived was stored.")).toBeInTheDocument();
    expect(screen.getByText("Not yet")).toBeInTheDocument();
  });

  it("offers to try again", async () => {
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/analytics/health`, () => apiError(403, "FORBIDDEN")),
    );
    renderApp("/admin/analytics?tab=health");
    expect(await screen.findByText("The report didn't load")).toBeInTheDocument();
  });

  it("has words for every event there is", () => {
    expect(Object.keys(EVENT_LABEL).sort()).toEqual(Object.keys(catalog.events).sort());
  });
});

describe("Traffic and demand, for admins", () => {
  it("names the sources, and leaves small groups without a name", async () => {
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/analytics/traffic`, () =>
        HttpResponse.json({
          ...period,
          dimensions: [
            {
              dimension: "channel",
              groups: [
                { value: "search", visits: { page_opened: 40, booking_sent: 4 }, share: 0.1 },
                { value: "direct", visits: { page_opened: 9, booking_sent: 1 }, share: null },
              ],
              small_groups: null,
            },
            {
              dimension: "country",
              groups: [
                { value: "EG", visits: { page_opened: 30, booking_sent: 5 }, share: 0.1667 },
                { value: null, visits: { page_opened: 15, booking_sent: 0 }, share: null },
              ],
              small_groups: { page_opened: 4, booking_sent: 0 },
            },
          ],
        }),
      ),
    );
    renderApp("/admin/analytics?tab=traffic");
    const sources = await screen.findByRole("region", { name: "Where visits come from" });
    expect(within(sources).getByRole("row", { name: "Search engines 40 4 10%" })).toBeVisible();
    expect(within(sources).getByRole("row", { name: /9 1 Not enough visits yet$/ })).toBeVisible();
    const countries = screen.getByRole("region", { name: "Countries" });
    expect(within(countries).getByRole("row", { name: "Egypt 30 5 17%" })).toBeVisible();
    expect(within(countries).getByRole("row", { name: /^Not known 15/ })).toBeVisible();
    expect(within(countries).getByRole("row", { name: /fewer than 5 visits 4 0/ })).toBeVisible();
  });

  it("shows what people look for and don't find", async () => {
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/analytics/demand`, () =>
        HttpResponse.json({
          ...period,
          searches: 12,
          empty: 3,
          lists: [
            {
              dimension: "destination",
              total: 2,
              groups: [
                { value: "siwa-oasis", searches: 8, empty: 3 },
                { value: null, searches: 4, empty: 0 },
              ],
            },
            { dimension: "category", total: 0, groups: [] },
          ],
          refusals: [{ reason: "sold_out", events: 2 }],
        }),
      ),
    );
    const { user } = renderApp("/admin/analytics?tab=demand&days=7");
    const places = await screen.findByRole("region", { name: "Places people looked for" });
    expect(within(places).getByRole("row", { name: "Siwa oasis 8 3" })).toBeVisible();
    expect(within(places).getByRole("row", { name: "No place chosen 4 0" })).toBeVisible();
    expect(screen.getByText("25% of them")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: "Not enough places left 2" })).toBeVisible();
    // The period stays when the report changes.
    await user.click(screen.getByRole("link", { name: "Overview" }));
    expect(await screen.findByRole("link", { name: "7 days", current: "page" })).toBeVisible();
  });
});
