import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import catalog from "../../../../../docs/analytics/catalog.json";

import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { AnalyticsHealth } from "../api";
import { EVENT_LABEL } from "./labels";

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

describe("Analytics for admins", () => {
  it("shows what was counted, what wasn't and how much browsers report", async () => {
    const asked = serve(makeHealth());
    const { user } = renderApp("/admin/analytics");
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

    await user.click(screen.getByRole("link", { name: "30 days" }));
    await screen.findByRole("link", { name: "30 days", current: "page" });
    expect(asked).toEqual(["7", "30"]);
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
    renderApp("/admin/analytics");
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
    renderApp("/admin/analytics");
    expect(await screen.findByText("The report didn't load")).toBeInTheDocument();
  });

  it("has words for every event there is", () => {
    expect(Object.keys(EVENT_LABEL).sort()).toEqual(Object.keys(catalog.events).sort());
  });
});
