import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { FLEXIBLE } from "@/test/cancellation";
import { tourFeatures } from "@/test/features";
import { API, apiError, makeUser, page, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { makeCard, makeTour } from "@/test/tours";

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

/** The price in the booking card. The bar on phones has its own. */
function headline() {
  return within(screen.getByRole("complementary", { name: "Book this tour" })).getByText(
    /per person/,
  );
}

describe("Tour page", () => {
  it("lists the confirmed features above what is included", async () => {
    serveTour({ tour: makeTour({ features: ["hotel_pickup", "private_tour"] }) });
    server.use(tourFeatures);
    renderApp(PATH);
    const section = await screen.findByRole("region", { name: "Good to know" });
    const items = await within(section).findAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual(["Hotel pickup", "Private tour"]);
    const included = screen.getByRole("region", { name: "What you get" });
    expect(section.compareDocumentPosition(included)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it.each([[[]], [undefined]])("has no such section without any: %s", async (features) => {
    // The edge can still hold an answer from before tours had features.
    serveTour({ tour: { ...makeTour(), features: features as unknown as string[] } });
    renderApp(PATH);
    await screen.findByRole("region", { name: "What you get" });
    expect(screen.queryByRole("region", { name: "Good to know" })).not.toBeInTheDocument();
  });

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
    const dates = screen.getByRole("region", { name: "Choose a date" });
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
    const list = await screen.findByRole("region", { name: "Choose a date" });
    expect(await within(list).findByText("$80")).toBeInTheDocument();
    expect(within(list).getByText("$60")).toBeInTheDocument();
    expect(headline()).toHaveTextContent("From $60 per person");

    // The cheaper date is sold out. The tour's "from" price follows only within the hour.
    const soldOut = dates.map((date) => ({
      ...date,
      available_capacity: date.id === "b" ? 0 : 3,
    }));
    server.use(http.get(`${API}/tours/${ID}/dates`, () => HttpResponse.json(soldOut)));
    await act(() => queryClient.refetchQueries({ queryKey: ["tours", "dates"] }));
    expect(await within(list).findByText("Sold out")).toBeInTheDocument();
    expect(headline()).toHaveTextContent(/^\$80 per person$/);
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
    const list = await screen.findByRole("region", { name: "Choose a date" });
    expect(await within(list).findAllByText("3 places left")).toHaveLength(2);
    expect(list).not.toHaveTextContent("$");
    expect(headline()).toHaveTextContent(/^\$65 per person$/);
  });

  it("shows the cancellation policy", async () => {
    serveTour();
    renderApp(PATH);
    const policy = await screen.findByRole("region", { name: "Cancellation" });
    expect(policy).toHaveTextContent("Flexible. Free cancellation until 24 hours");
    const [free, full] = within(policy).getAllByRole("listitem");
    expect(free).toHaveTextContent("FreeUp to 24 hours before the start");
    expect(full).toHaveTextContent("Full priceAfter that, until the start");
  });

  it("shows a policy with many periods as a table", async () => {
    const rules = [168, 72, 24, 0].map((min_hours_before, i) => ({
      min_hours_before,
      penalty_percent: [0, 25, 50, 100][i] ?? 0,
    }));
    serveTour({ tour: makeTour({ cancellation_terms: { ...FLEXIBLE, rules } }) });
    renderApp(PATH);
    const policy = await screen.findByRole("region", { name: "Cancellation" });
    expect(within(policy).getAllByRole("row")).toHaveLength(5);
  });

  it("chooses the first date with places, and books the one that is chosen", async () => {
    serveTour({
      dates: [
        { id: "a", date: "2026-12-20", available_capacity: 0 },
        { id: "b", date: "2026-12-21", available_capacity: 3, price_per_person: "65.00" },
        { id: "c", date: "2026-12-22", available_capacity: 1, price_per_person: "80.00" },
      ],
    });
    const { user } = renderApp(PATH);
    const [soldOut, first, second] = await screen.findAllByRole("radio");
    expect(soldOut).toBeDisabled();
    expect(first).toBeChecked();
    const bar = screen.getByRole("region", { name: "Your choice" });
    const book = () =>
      screen.getAllByRole("link", { name: "Request to book" }).map((a) => a.getAttribute("href"));
    expect(bar).toHaveTextContent("$65 per person");
    expect(book()).toEqual(Array(2).fill(`${PATH}/book?date=b&month=2026-12`));

    await user.click(second as HTMLElement);
    expect(bar).toHaveTextContent("$80 per person");
    expect(bar).toHaveTextContent("Tue, Dec 22");
    expect(book()).toEqual(Array(2).fill(`${PATH}/book?date=c&month=2026-12`));
  });

  it("says so when the chosen date sells out, and doesn't choose another day by itself", async () => {
    const dates = ["a", "b", "c"].map((id, i) => ({
      id,
      date: `2026-12-2${i}`,
      available_capacity: 3,
    }));
    serveTour({ dates });
    const { user, queryClient } = renderApp(PATH);
    await user.click((await screen.findAllByRole("radio"))[1] as HTMLElement);
    server.use(
      http.get(`${API}/tours/${ID}/dates`, () =>
        HttpResponse.json(dates.map((d) => (d.id === "b" ? { ...d, available_capacity: 0 } : d))),
      ),
    );
    await act(() => queryClient.refetchQueries({ queryKey: ["tours", "dates"] }));
    await screen.findByText("Sold out");
    const card = screen.getByRole("complementary", { name: "Book this tour" });
    expect(within(card).getByRole("status")).toHaveTextContent(
      "That date can't be booked any more. Choose another one.",
    );
    expect(screen.queryByRole("radio", { checked: true })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Request to book" })).not.toBeInTheDocument();

    // The bar on phones leads to the dates that are left.
    const bar = screen.getByRole("region", { name: "Your choice" });
    await user.click(within(bar).getByRole("button", { name: "Choose a date" }));
    const [first] = screen.getAllByRole("radio");
    expect(first).toHaveFocus();
    await user.click(first as HTMLElement);
    expect(within(card).getByRole("status")).toBeEmptyDOMElement();
    expect(within(bar).getByRole("link", { name: "Request to book" })).toBeInTheDocument();
  });

  it("remembers the chosen date in the address", async () => {
    serveTour({
      dates: ["a", "b"].map((id, i) => ({ id, date: `2026-12-2${i}`, available_capacity: 3 })),
    });
    // The old name in the address gets corrected without losing the date.
    const { user, router } = renderApp(`/tours/${ID}?date=b`);
    const [first, second] = await screen.findAllByRole("radio");
    expect(second).toBeChecked();
    await waitFor(() => expect(router.state.location.pathname).toBe(PATH));
    expect(router.state.location.search).toBe("?date=b");
    await user.click(first as HTMLElement);
    expect(router.state.location.search).toBe("?date=a&month=2026-12");
  });

  it("shows the chosen date also when the first six are sold out", async () => {
    serveTour({
      dates: Array.from({ length: 8 }, (_, i) => ({
        id: `d${i}`,
        date: `2026-12-${20 + i}`,
        available_capacity: i < 7 ? 0 : 5,
      })),
    });
    renderApp(PATH);
    expect(await screen.findByRole("radio", { checked: true })).toBeEnabled();
  });

  describe("month by month", () => {
    const dates = [
      { id: "jan", date: "2099-01-30", available_capacity: 3 },
      { id: "feb1", date: "2099-02-01", available_capacity: 0 },
      { id: "feb2", date: "2099-02-03", available_capacity: 2 },
      { id: "mar", date: "2099-03-05", available_capacity: 0 },
    ];
    const month = () => screen.findByRole("combobox", { name: "Month" });
    const shownIds = () =>
      screen.queryAllByRole<HTMLInputElement>("radio").map((radio) => radio.value);

    it("shows the dates of the chosen month, and chooses the first one with places", async () => {
      serveTour({ dates });
      const { user, router } = renderApp(PATH);
      const select = await month();
      expect(select).toHaveValue("2099-01");
      expect(
        within(select)
          .getAllByRole("option")
          .map((option) => option.textContent),
      ).toEqual(["January 2099", "February 2099", "March 2099 (sold out)"]);
      expect(shownIds()).toEqual(["jan"]);

      await user.selectOptions(select, "February 2099");
      expect(shownIds()).toEqual(["feb1", "feb2"]);
      expect(screen.getByText("2 dates in February 2099")).toBeInTheDocument();
      expect(screen.getByRole("radio", { checked: true })).toHaveAttribute("value", "feb2");
      expect(router.state.location.search).toBe("?month=2099-02");
    });

    it("opens with the month of the search", async () => {
      serveTour({ dates });
      renderApp(`${PATH}?month=2099-02`);
      expect(await month()).toHaveValue("2099-02");
      expect(shownIds()).toEqual(["feb1", "feb2"]);
    });

    it("lets the chosen date decide when the month in the address is another", async () => {
      serveTour({ dates });
      const { user, router } = renderApp(`${PATH}?month=2099-01&date=feb2`);
      expect(await month()).toHaveValue("2099-02");
      // Another month ends the choice of the date.
      await user.selectOptions(await month(), "January 2099");
      expect(shownIds()).toEqual(["jan"]);
      expect(router.state.location.search).toBe("?month=2099-01");
    });

    it("says so when the month has no places, and leads to the others", async () => {
      serveTour({ dates });
      const { user } = renderApp(`${PATH}?month=2099-05`);
      expect(await month()).toHaveValue("2099-05");
      expect(screen.getByText("No dates in May 2099. Choose another month.")).toBeInTheDocument();
      expect(shownIds()).toEqual([]);
      const bar = screen.getByRole("region", { name: "Your choice" });
      expect(bar).toHaveTextContent("No places in May 2099.");
      await user.click(within(bar).getByRole("button", { name: "Choose a month" }));
      expect(await month()).toHaveFocus();

      await user.selectOptions(await month(), "March 2099 (sold out)");
      expect(screen.getByText("March 2099 is sold out. Choose another month.")).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Request to book" })).not.toBeInTheDocument();
    });

    it.each(["2020-01", "2099-13", "soon"])("ignores %s in the address", async (value) => {
      serveTour({ dates });
      renderApp(`${PATH}?month=${value}`);
      expect(await month()).toHaveValue("2099-01");
      expect(within(await month()).getAllByRole("option")).toHaveLength(3);
    });

    it("stays in the month when its chosen date disappears", async () => {
      serveTour({ dates: [...dates, { id: "feb3", date: "2099-02-05", available_capacity: 1 }] });
      const { user, queryClient } = renderApp(`${PATH}?date=jan`);
      await user.selectOptions(await month(), "February 2099");
      await user.click(screen.getAllByRole("radio")[2] as HTMLElement);
      serveTour({ dates });
      await act(() => queryClient.refetchQueries({ queryKey: ["tours", "dates"] }));
      await screen.findByText("That date can't be booked any more. Choose another one.");
      expect(await month()).toHaveValue("2099-02");
      expect(screen.queryByRole("radio", { checked: true })).not.toBeInTheDocument();
    });

    it("leads to the months when the chosen date sold out and its month is full", async () => {
      serveTour({ dates });
      const { user } = renderApp(`${PATH}?date=mar`);
      expect(await month()).toHaveValue("2099-03");
      expect(screen.getByText("March 2099 is sold out. Choose another month.")).toBeInTheDocument();
      const bar = screen.getByRole("region", { name: "Your choice" });
      await user.click(within(bar).getByRole("button", { name: "Choose a month" }));
      expect(await month()).toHaveFocus();
    });

    it("shows a month that is over here but not yet where the tour happens", async () => {
      serveTour({ dates: [{ id: "old", date: "2020-01-31", available_capacity: 0 }, ...dates] });
      const { user } = renderApp(PATH);
      await user.selectOptions(await month(), "January 2020 (sold out)");
      expect(shownIds()).toEqual(["old"]);
    });

    it("keeps a list that was unfolded for a saved date", async () => {
      serveTour({
        dates: Array.from({ length: 9 }, (_, i) => ({
          id: `d${i}`,
          date: `2099-01-1${i}`,
          available_capacity: 2,
        })),
      });
      const { user } = renderApp(`${PATH}?date=d8`);
      await month();
      expect(shownIds()).toHaveLength(9);
      await user.click(screen.getAllByRole("radio")[1] as HTMLElement);
      expect(shownIds()).toHaveLength(9);
    });

    it("names no month for a tour without dates", async () => {
      serveTour({ dates: [] });
      renderApp(`${PATH}?month=2099-05`);
      expect(await screen.findByText("No dates are open right now.")).toBeInTheDocument();
      expect(screen.queryByRole("combobox", { name: "Month" })).not.toBeInTheDocument();
      expect(screen.queryByRole("region", { name: "Your choice" })).not.toBeInTheDocument();
    });

    it("lets a provider look through the months too", async () => {
      serveTour({ dates });
      server.use(...signedInAs(makeUser({ role: "provider" })));
      const { user } = renderApp(PATH);
      await screen.findByText("Only traveler accounts can book tours.");
      await user.selectOptions(await month(), "February 2099");
      expect(
        within(screen.getByRole("region", { name: "Dates" })).getAllByRole("listitem"),
      ).toHaveLength(2);
    });
  });

  it("offers nothing to book when every date is sold out", async () => {
    serveTour({ dates: [{ id: "a", date: "2026-12-20", available_capacity: 0 }] });
    renderApp(PATH);
    await screen.findByText("Sold out");
    expect(screen.queryByRole("link", { name: "Request to book" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Your choice" })).not.toBeInTheDocument();
  });

  it("shows dates to a provider, without a choice", async () => {
    serveTour();
    server.use(...signedInAs(makeUser({ role: "provider" })));
    renderApp(PATH);
    expect(await screen.findByText("Only traveler accounts can book tours.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Dates" })).toHaveTextContent("3 places left");
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("shows other tours in the same place, without this one", async () => {
    serveTour();
    let asked = "";
    server.use(
      http.get(`${API}/tours`, ({ request }) => {
        asked = new URL(request.url).search;
        return HttpResponse.json(
          page([makeCard({ id: ID }), makeCard({ id: "t2", title: "Balloon ride" })]),
        );
      }),
    );
    renderApp(PATH);
    const more = await screen.findByRole("region", { name: "More tours in Luxor" });
    expect(within(more).getAllByRole("article")).toHaveLength(1);
    expect(more).toHaveTextContent("Balloon ride");
    expect(asked).toContain("destination=luxor");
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
    const dates = await screen.findByRole("region", { name: "Choose a date" });

    expect(await within(dates).findByText("Sold out")).toBeInTheDocument();
    expect(within(dates).getAllByRole("radio")).toHaveLength(6);
    await user.click(within(dates).getByRole("button", { name: "Show all 9 dates" }));
    expect(within(dates).getAllByRole("radio")).toHaveLength(9);
    expect(within(dates).getAllByRole("radio")[6]).toHaveFocus();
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
    const dates = await screen.findByRole("region", { name: "Choose a date" });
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
