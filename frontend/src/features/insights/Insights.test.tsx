import { act, fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import catalog from "../../../../docs/analytics/catalog.json";

import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { asProvider } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import { type Area, type Funnel, lastDays, type Overview, type TourReport } from "./api";
import { percent, STEP } from "./labels";

const TOUR = "01a26763-cfcd-7502-80a1-227baac96ac5";
const GONE = "01a26763-cfcd-7502-80a1-227baac96ac6";
const about = {
  first_day: "2026-12-20",
  last_day: "2026-12-22",
  counting_since: "2026-12-01",
  updated_at: "2026-12-22T10:00:00Z",
};
const day = (start: string, visits: number, requests: number) => ({
  start,
  values: { visits, views: visits * 2, requests, accepted: 0 },
});

function makeOverview(overrides: Partial<Overview> = {}): Overview {
  return {
    ...about,
    by: "day",
    figures: [
      { name: "visits", value: 1200, previous: 900 },
      { name: "views", value: 2400, previous: 1800 },
      { name: "requests", value: 12, previous: 0 },
      { name: "accepted", value: 7, previous: 0 },
    ],
    value: [{ currency: "USD", amount: "1250.50", previous: "0.00" }],
    series: [day("2026-12-20", 700, 5), day("2026-12-21", 0, 0), day("2026-12-22", 500, 7)],
    ...overrides,
  };
}

function steps(counts: number[], first = counts[0] ?? 0): Funnel["steps"] {
  return Object.keys(STEP).map((event, i) => ({
    event,
    optional: event === "sign_in_asked",
    visits: counts[i] ?? 0,
    share: first >= 20 ? (counts[i] ?? 0) / first : null,
  }));
}

const tours: TourReport = {
  ...about,
  total: 2,
  items: [
    {
      subject_id: TOUR,
      label: "Valley of the Kings",
      steps: steps([1000, 50, 100, 60, 30]),
      figures: { visits: 1000, views: 2000, requests: 12, accepted: 7 },
      value: [{ currency: "USD", amount: "1250.50" }],
    },
    {
      subject_id: GONE,
      label: null,
      steps: steps([5]),
      figures: { visits: 5, views: 5, requests: 0, accepted: 0 },
      value: [],
    },
  ],
};

function reports(area: Area, overview = makeOverview()) {
  const asked: URLSearchParams[] = [];
  const base = `${API}/${area}/analytics`;
  server.use(
    http.get(`${base}/overview`, ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json(overview);
    }),
    http.get(`${base}/tours`, () => HttpResponse.json(tours)),
    http.get(`${base}/funnel`, ({ request }) => {
      const one = new URL(request.url).searchParams.get("subject_id");
      return HttpResponse.json({
        ...about,
        subject_id: one,
        steps: one ? steps([10, 1, 2, 1, 1]) : steps([1000, 50, 100, 60, 30]),
      });
    }),
  );
  return asked;
}

describe("Insights for providers", () => {
  it("shows the figures, the days, how far visits get and every tour", async () => {
    server.use(...asProvider().handlers);
    const asked = reports("provider");
    const { user } = renderApp("/provider/insights");
    expect(await screen.findByText("1,200")).toBeInTheDocument();
    expect(screen.getByText("2,400 tour views · 900 in the 30 days before")).toBeInTheDocument();
    expect(screen.getAllByText("$1,250.50")).not.toHaveLength(0);

    const funnel = screen.getByRole("region", { name: "How far visits get" });
    const [first, login] = await within(funnel).findAllByRole("listitem");
    expect(first).toHaveTextContent("Looked at a tour1,000100%");
    expect(login).toHaveTextContent("Only people who weren't logged in yet505%");

    const list = screen.getByRole("region", { name: "Tour by tour" });
    expect(
      await within(list).findByRole("row", {
        name: "Valley of the Kings 1,000 100 30 3% 12 $1,250.50",
      }),
    ).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "Valley of the Kings" })).toHaveAttribute(
      "href",
      `/provider/tours/${TOUR}`,
    );
    expect(
      within(list).getByRole("row", { name: "Removed tour 5 0 0 Not enough visits yet 0 None" }),
    ).toBeInTheDocument();

    await user.click(screen.getByText("Show as a table"));
    const days = within(screen.getByRole("group", { name: "Days" })).getAllByRole("row");
    expect(days[1]).toHaveTextContent("Dec 22, 2026500"); // the newest first

    await user.click(screen.getByRole("link", { name: "90 days" }));
    await screen.findByRole("link", { name: "90 days", current: "page" });
    expect(asked.map((query) => query.get("by"))).toEqual(["day", "week"]);
  });

  it("explores the bars with the keyboard and the pointer", async () => {
    server.use(...asProvider().handlers);
    reports("provider");
    const { user } = renderApp("/provider/insights");
    const chart = await screen.findByRole("group", { name: "Visits" });
    act(() => chart.focus());
    await user.keyboard("{End}");
    expect(chart).toHaveTextContent("500 on Tue, Dec 22, 2026");
    await user.keyboard("{ArrowLeft}");
    expect(chart).toHaveTextContent("0 on Mon, Dec 21, 2026");
    await user.keyboard("{Home}{ArrowLeft}");
    expect(chart).toHaveTextContent("700 on Sun, Dec 20, 2026");
    await user.keyboard("{Escape}");
    expect(chart).not.toHaveTextContent("Dec 20, 2026");

    vi.spyOn(chart, "getBoundingClientRect").mockReturnValue(new DOMRect(100, 0, 300, 160));
    fireEvent.pointerMove(chart, { clientX: 390 });
    expect(chart).toHaveTextContent("500 on Tue, Dec 22, 2026");
    fireEvent.pointerLeave(chart);
    expect(chart).not.toHaveTextContent("Dec 22, 2026");
  });

  it("follows one tour, without percentages for a few visits", async () => {
    server.use(...asProvider().handlers);
    reports("provider");
    const { user, router } = renderApp("/provider/insights");
    const choice = await screen.findByRole("combobox", { name: "Tour" });
    await within(choice).findByRole("option", { name: "Valley of the Kings" });
    expect(within(choice).queryByRole("option", { name: "Removed tour" })).toBeNull();
    await user.selectOptions(choice, "Valley of the Kings");
    expect(await screen.findByText(/they start at 20/)).toBeInTheDocument();
    expect(router.state.location.search).toBe(`?tour=${TOUR}`);
  });

  it("tells a new provider what will be here", async () => {
    server.use(...asProvider().handlers);
    reports(
      "provider",
      makeOverview({
        figures: [{ name: "visits", value: 0, previous: null }],
        value: [],
        counting_since: "2026-12-21",
      }),
    );
    renderApp("/provider/insights");
    expect(await screen.findByText("No visits in this period")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "your tours" })).toBeInTheDocument();
  });

  it("says when counting began, and compares with nothing before it", async () => {
    server.use(...asProvider().handlers);
    reports(
      "provider",
      makeOverview({
        counting_since: "2026-12-21",
        figures: makeOverview().figures.map((figure) => ({ ...figure, previous: null })),
        value: [],
      }),
    );
    renderApp("/provider/insights");
    expect(await screen.findByText("Counting began on Mon, Dec 21, 2026.")).toBeInTheDocument();
    expect(screen.queryByText(/days before/)).toBeNull();
  });

  it("is not there before the approval", async () => {
    server.use(...asProvider({ approval_status: "pending" }).handlers);
    renderApp("/provider/insights");
    expect(await screen.findByRole("heading", { name: "Not open yet" })).toBeInTheDocument();
  });

  it("offers to try again", async () => {
    server.use(...asProvider().handlers);
    reports("provider");
    server.use(http.get(`${API}/provider/analytics/overview`, () => apiError(403, "FORBIDDEN")));
    renderApp("/provider/insights");
    expect(await screen.findByText("The report didn't load")).toBeInTheDocument();
  });
});

describe("Analytics overview for admins", () => {
  it("shows all tours, and links to the admin's page about each", async () => {
    server.use(...asAdmin);
    reports("admin");
    renderApp("/admin/analytics");
    expect(await screen.findByRole("link", { name: "Valley of the Kings" })).toHaveAttribute(
      "href",
      `/admin/tours/${TOUR}`,
    );
  });
});

describe("The parts of the reports", () => {
  it("counts days in UTC, today included", () => {
    expect(lastDays(7, new Date("2026-12-22T23:59:00Z"))).toEqual({
      from: "2026-12-16",
      to: "2026-12-22",
    });
  });

  it("rounds shares without making a few into none", () => {
    expect([0, 0.004, 0.126, 1, null].map(percent)).toEqual([
      "0%",
      "under 1%",
      "13%",
      "100%",
      null,
    ]);
  });

  it("has words for steps that exist", () => {
    expect(Object.keys(catalog.events)).toEqual(expect.arrayContaining(Object.keys(STEP)));
  });
});
