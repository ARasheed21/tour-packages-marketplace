import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { makeTour } from "@/test/tours";

const ID = "01a26763-cfcd-7502-80a1-227baac96ac5";
const PATH = `/tours/${ID}/valley-of-the-kings-day-tour-124a5a`;

function review(n: number, comment: string | null = `Comment ${n}`) {
  return {
    id: `r${n}`,
    rating: 5,
    comment,
    reviewer_name: "Mona H.",
    confirmed: true,
    created_at: "2026-11-20T10:00:00Z",
  };
}

function serveTour({
  tour = makeTour(),
  dates = [{ id: "a", date: "2026-12-20", available_capacity: 3 }],
  reviews = [review(1)],
}: {
  tour?: ReturnType<typeof makeTour>;
  dates?: {
    id: string;
    date: string;
    available_capacity: number;
    price_per_person?: string;
  }[];
  reviews?: ReturnType<typeof review>[];
} = {}) {
  server.use(
    http.get(`${API}/tours/${ID}`, () => HttpResponse.json(tour)),
    http.get(`${API}/tours/${ID}/dates`, () => HttpResponse.json(dates)),
    http.get(`${API}/tours/${ID}/reviews`, () => HttpResponse.json(page(reviews))),
  );
}

describe("Tour page", () => {
  it("shows everything a visitor needs to decide", async () => {
    serveTour();
    renderApp(PATH);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Valley of the Kings Day Tour" }),
    ).toBeInTheDocument();
    expect(document.title).toMatch(/^Valley of the Kings Day Tour/);
    const main = screen.getByRole("main");
    for (const text of [
      "$65",
      "Up to 12 people",
      "Luxor main square",
      "Local guide",
      "Tips",
      "Free cancellation until 24 hours before the start.",
      "Nile Adventures",
    ])
      expect(main).toHaveTextContent(text);
    const dates = screen.getByRole("region", { name: "Dates" });
    expect(await within(dates).findByText("Sun, Dec 20, 2026")).toBeInTheDocument();
    expect(dates).toHaveTextContent("3 places left");
    const reviews = screen.getByRole("region", { name: "Reviews" });
    expect(await within(reviews).findByText("Comment 1")).toBeInTheDocument();
    expect(reviews).toHaveTextContent("Mona H.");
  });

  it("asks for the dates without waiting for the tour", async () => {
    serveTour();
    let arrive = () => {};
    const tourArrives = new Promise<void>((resolve) => (arrive = resolve));
    let datesAsked = false;
    server.use(
      http.get(`${API}/tours/${ID}`, async () => {
        await tourArrives;
        return HttpResponse.json(makeTour());
      }),
      http.get(`${API}/tours/${ID}/dates`, () => {
        datesAsked = true;
        return HttpResponse.json([]);
      }),
    );
    renderApp(PATH);
    expect(await screen.findByText("Loading the tour")).toBeInTheDocument();
    await waitFor(() => expect(datesAsked).toBe(true));
    arrive();
    expect(await screen.findByText("No dates are open right now.")).toBeInTheDocument();
  });

  it('says "From", and names the price of each date, only when prices differ', async () => {
    const dates = [
      { id: "a", date: "2026-12-20", available_capacity: 3, price_per_person: "80.00" },
      { id: "b", date: "2026-12-21", available_capacity: 3, price_per_person: "60.00" },
    ];
    serveTour({ tour: makeTour({ from_price: "60.00" }), dates });
    const { queryClient } = renderApp(PATH);
    const list = await screen.findByRole("region", { name: "Dates" });
    expect(await within(list).findByText("$80")).toBeInTheDocument();
    expect(within(list).getByText("$60")).toBeInTheDocument();
    expect(screen.getByText(/per person/)).toHaveTextContent("From $60 per person");

    // The cheaper date is sold out. The tour's "from" price follows only within the hour.
    const soldOut = dates.map((date) => ({
      ...date,
      available_capacity: date.id === "b" ? 0 : 3,
    }));
    server.use(http.get(`${API}/tours/${ID}/dates`, () => HttpResponse.json(soldOut)));
    await act(() => queryClient.refetchQueries({ queryKey: ["tours", "dates"] }));
    expect(await within(list).findByText("Sold out")).toBeInTheDocument();
    expect(screen.getByText(/per person/)).toHaveTextContent(/^\$80 per person$/);
  });

  it("names the price once when every date has the same", async () => {
    serveTour({
      dates: ["a", "b"].map((id, i) => ({
        id,
        date: `2026-12-2${i}`,
        available_capacity: 3,
        price_per_person: "65.00",
      })),
    });
    renderApp(PATH);
    const list = await screen.findByRole("region", { name: "Dates" });
    expect(await within(list).findAllByText("3 places left")).toHaveLength(2);
    expect(list).not.toHaveTextContent("$");
    expect(screen.getByText(/per person/)).toHaveTextContent(/^\$65 per person$/);
  });

  it("shows the cancellation policy", async () => {
    serveTour();
    renderApp(PATH);
    const policy = await screen.findByRole("region", { name: "Cancellation" });
    expect(policy).toHaveTextContent("Flexible. Free cancellation until 24 hours");
    expect(policy).toHaveTextContent("Up to 24 hours before the startFree");
    expect(policy).toHaveTextContent("After that, until the start100%");
  });

  it("marks full dates and folds a long list", async () => {
    serveTour({
      dates: Array.from({ length: 9 }, (_, i) => ({
        id: `d${i}`,
        date: `2026-12-${20 + i}`,
        available_capacity: i === 0 ? 0 : 5,
      })),
    });
    const { user } = renderApp(PATH);
    const dates = await screen.findByRole("region", { name: "Dates" });

    expect(await within(dates).findByText("Sold out")).toBeInTheDocument();
    expect(within(dates).getAllByRole("listitem")).toHaveLength(6);
    await user.click(within(dates).getByRole("button", { name: "Show all 9 dates" }));
    expect(within(dates).getAllByRole("listitem")).toHaveLength(9);
  });

  it("folds a provider's very long description", async () => {
    const tour = makeTour();
    serveTour({
      tour: { ...tour, provider: { ...tour.provider, description: "Nile. ".repeat(300) } },
    });
    const { user } = renderApp(PATH);
    const provider = await screen.findByRole("region", { name: "Your provider" });
    await user.click(within(provider).getByRole("button", { name: "Read more" }));
    expect(within(provider).getByRole("button", { name: "Show less" })).toBeInTheDocument();
  });

  it("works for a new tour without photos, dates, reviews or a policy", async () => {
    serveTour({
      tour: makeTour({
        images: [],
        review_count: 0,
        average_rating: "0.00",
        cancellation_terms: null,
        included_items: [],
        excluded_items: [],
      }),
      dates: [],
      reviews: [],
    });
    renderApp(PATH);

    expect(await screen.findByText("No dates are open right now.")).toBeInTheDocument();
    expect(screen.getAllByText("No rating yet").length).toBeGreaterThan(0);
    expect(screen.queryByText("Not included")).not.toBeInTheDocument();
    expect(screen.queryByText("Cancellation")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /photo/i })).not.toBeInTheDocument();
  });

  it("says which reviews count for the rating", async () => {
    serveTour({ reviews: [review(1), { ...review(2), confirmed: false }] });
    renderApp(PATH);
    await screen.findByText("Comment 2");
    expect(screen.getAllByText("Confirmed traveler")).toHaveLength(1);
    expect(screen.getByText(/rating counts confirmed travelers only/)).toBeInTheDocument();
  });

  it("opens the photos full screen and moves with the arrow keys", async () => {
    serveTour();
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Open photo 1 of 2" }));

    const viewer = await screen.findByRole("dialog", { name: /Photos of Valley/ });
    expect(within(viewer).getByRole("img", { name: "Tomb entrance" })).toBeInTheDocument();
    await user.keyboard("{ArrowRight}");
    expect(within(viewer).getByText("2 of 2")).toBeInTheDocument();
    await user.keyboard("{ArrowRight}");
    expect(within(viewer).getByText("1 of 2")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("corrects an old name in the address", async () => {
    serveTour();
    const { router } = renderApp(`/tours/${ID}`);
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(router.state.location.pathname).toBe(PATH));
  });

  it.each([ID, "not-an-id"])("explains a tour that is gone (%s)", async (id) => {
    server.use(http.get(`${API}/tours/*`, () => apiError(404, "NOT_FOUND")));
    renderApp(`/tours/${id}/some-tour`);
    expect(
      await screen.findByRole("heading", { name: "This tour is not available" }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("main")).getByRole("link", { name: "See all tours" }),
    ).toHaveAttribute("href", "/tours");
  });

  it("keeps the page when only the dates fail", async () => {
    serveTour();
    server.use(http.get(`${API}/tours/${ID}/dates`, () => apiError(500, "INTERNAL_ERROR")));
    renderApp(PATH);
    const dates = await screen.findByRole("region", { name: "Dates" });
    expect(await within(dates).findByRole("alert")).toHaveTextContent("req-123");
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  it("keeps the tour on screen when asking again fails", async () => {
    serveTour();
    const { queryClient } = renderApp(PATH);
    await screen.findByText("Comment 1");
    await screen.findByText("3 places left");

    const failing = () => apiError(500, "INTERNAL_ERROR");
    server.use(
      http.get(`${API}/tours/${ID}`, failing),
      http.get(`${API}/tours/${ID}/dates`, failing),
    );
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["tours"] });
      // The page hears about it a moment later.
      await new Promise((resolve) => setTimeout(resolve, 20));
    });

    expect(queryClient.getQueryState(["tours", "detail", ID])?.status).toBe("error");
    expect(
      screen.getByRole("heading", { level: 1, name: "Valley of the Kings Day Tour" }),
    ).toBeInTheDocument();
    expect(screen.getByText("3 places left")).toBeInTheDocument();
  });
});
