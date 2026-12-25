import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { PricingReport } from "../api";

type Result = PricingReport["results"][number];

function result(overrides: Partial<Result>): Result {
  return {
    answer: "used",
    direction: "raise",
    suggestions: 0,
    bookings_per_day_before: null,
    bookings_per_day_after: null,
    past_dates: 0,
    share_sold: null,
    ...overrides,
  };
}

function makeReport(overrides: Partial<PricingReport> = {}): PricingReport {
  return {
    days: 90,
    min_results: 20,
    counts: { open: 3, used: 1240, dismissed: 7, expired: 11 },
    dismiss_reasons: [
      { reason: "too_high", suggestions: 5 },
      { reason: null, suggestions: 2 },
    ],
    reasons: [
      { code: "filling_fast", open: 3, used: 24, dismissed: 7, expired: 1 },
      { code: "a_new_rule", open: 0, used: 1, dismissed: 0, expired: 10 },
    ],
    results: [
      result({
        suggestions: 24,
        bookings_per_day_before: 0.1429,
        bookings_per_day_after: 0.004,
        past_dates: 21,
        share_sold: 0.835,
      }),
      result({ direction: "cut", suggestions: 20, bookings_per_day_after: 0, past_dates: 19 }),
      result({ answer: "dismissed", suggestions: 6 }),
      result({ answer: "dismissed", direction: "cut" }),
    ],
    ...overrides,
  };
}

function serve(report: PricingReport) {
  const asked: (string | null)[] = [];
  server.use(
    ...asAdmin,
    http.get(`${API}/admin/pricing/report`, ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("days"));
      return HttpResponse.json(report);
    }),
  );
  return asked;
}

describe("What became of the price suggestions, for admins", () => {
  it("shows the counts, the reasons, and before and after", async () => {
    const asked = serve(makeReport());
    const { user } = renderApp("/admin/pricing");
    const compared = await screen.findByRole("region", { name: "Before and after the answer" });
    expect(
      within(compared).getByRole("row", {
        name: "Used, higher price 24 0.14 under 0.01 21 84%",
      }),
    ).toBeVisible();
    expect(
      within(compared).getByText("This shows what happened next, not what the suggestion caused."),
    ).toBeVisible();
    expect(screen.getByText("1,240")).toBeVisible();
    const why = screen.getByRole("region", { name: "Why prices were suggested" });
    expect(within(why).getByRole("row", { name: "Filling fast 24 7 3 1" })).toBeVisible();
    // A rule that this version of the page doesn't know yet.
    expect(within(why).getByRole("row", { name: "a_new_rule 1 0 0 10" })).toBeVisible();
    const refused = screen.getByRole("region", { name: "Why they were dismissed" });
    expect(within(refused).getByRole("row", { name: "The price is too high 5" })).toBeVisible();
    expect(within(refused).getByRole("row", { name: "No answer 2" })).toBeVisible();

    await user.click(screen.getByRole("link", { name: "365 days" }));
    await screen.findByRole("link", { name: "365 days", current: "page" });
    expect(asked).toEqual(["90", "365"]);
  });

  it("says when there is too little for an average", async () => {
    serve(makeReport());
    renderApp("/admin/pricing");
    const compared = await screen.findByRole("region", { name: "Before and after the answer" });
    const row = (name: string) => within(compared).getByRole("row", { name });
    expect(row("Dismissed, higher price 6 Too few Too few 0 Too few")).toBeVisible();
    // Enough of them, but their dates were all new: there is no time before.
    expect(row("Used, lower price 20 Not known 0.00 19 Too few")).toBeVisible();
  });

  it("says when nothing was suggested, and when nothing was dismissed", async () => {
    const none = { open: 0, used: 0, dismissed: 0, expired: 0 };
    serve(makeReport({ counts: none, dismiss_reasons: [], reasons: [] }));
    const { unmount } = renderApp("/admin/pricing");
    expect(await screen.findByText(/^No prices were suggested in this period/)).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    unmount();
    serve(makeReport({ counts: { ...none, used: 1 }, dismiss_reasons: [] }));
    renderApp("/admin/pricing");
    expect(await screen.findByText("No suggestion was dismissed.")).toBeVisible();
  });

  it("offers to try again", async () => {
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/pricing/report`, () => apiError(403, "FORBIDDEN")),
    );
    renderApp("/admin/pricing");
    expect(await screen.findByText("The report didn't load")).toBeInTheDocument();
  });
});
