import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { formatMonth } from "@/lib/format";
import { comingMonths } from "@/lib/months";
import { tourFeatures } from "@/test/features";
import { API, apiError, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { makeAnswer, makeFound, serveSearch } from "@/test/search";
import { server } from "@/test/server";
import { CATEGORIES, DESTINATIONS, makeCard } from "@/test/tours";

/** Answers every search with one tour and remembers what was asked. */
function recordSearches() {
  const searches: Record<string, string>[] = [];
  server.use(
    http.get(`${API}/tours`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      query.delete("limit");
      searches.push(Object.fromEntries(query));
      return HttpResponse.json(page([makeCard()]));
    }),
    http.get(`${API}/destinations`, () => HttpResponse.json(DESTINATIONS)),
    http.get(`${API}/categories`, () => HttpResponse.json(CATEGORIES)),
  );
  return searches;
}

const filters = () => screen.getByRole("group", { name: "Filters" });

describe("Tour list", () => {
  it("shows what matters about a tour", async () => {
    recordSearches();
    renderApp("/tours");

    const card = await screen.findByRole("article");
    expect(
      within(card).getByRole("link", { name: "Valley of the Kings Day Tour" }),
    ).toHaveAttribute(
      "href",
      "/tours/01a26763-cfcd-7502-80a1-227baac96ac5/valley-of-the-kings-day-tour-124a5a",
    );
    expect(card).toHaveTextContent("Luxor");
    expect(card).toHaveTextContent("1 day");
    expect(card).toHaveTextContent("$65 per person");
    expect(within(card).getByText("Rated 4.8 out of 5, 12 reviews")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("1 tour");
  });

  it('says "From" only when the dates have different prices', async () => {
    server.use(
      http.get(`${API}/tours`, () =>
        HttpResponse.json(
          page([
            makeCard({ id: "a", from_price: "50.00", prices_differ: true }),
            makeCard({ id: "b", from_price: "80.00", prices_differ: false }),
          ]),
        ),
      ),
    );
    renderApp("/tours");
    const [differs, same] = await screen.findAllByRole("article");
    expect(differs).toHaveTextContent("From $50 per person");
    expect(same).toHaveTextContent("$80 per person");
    expect(same).not.toHaveTextContent("From");
  });

  it("finds tours for a month, and opens them with it", async () => {
    const searches = recordSearches();
    const { user, router } = renderApp("/tours");
    await screen.findByRole("article");
    const [month = ""] = comingMonths(2).slice(-1);
    const name = formatMonth(month);
    await user.selectOptions(within(filters()).getByLabelText("Month"), name);

    await waitFor(() => expect(searches.at(-1)).toEqual({ month, sort: "newest" }));
    const link = await screen.findByRole("link", { name: "Valley of the Kings Day Tour" });
    await waitFor(() =>
      expect(link.getAttribute("href")).toMatch(new RegExp(`\\?month=${month}$`)),
    );
    await user.click(screen.getByRole("button", { name: `Remove filter: ${name}` }));
    expect(router.state.location.search).toBe("");
  });

  it("keeps a month that is over in sight, so that it can be taken away", async () => {
    recordSearches();
    renderApp("/tours?month=2020-01");
    await screen.findByRole("article");
    const select = within(filters()).getByLabelText("Month");
    expect(select).toHaveDisplayValue("January 2020");
    expect(screen.getByRole("button", { name: "Remove filter: January 2020" })).toBeVisible();
  });

  it("asks the API for the filters in the address", async () => {
    const searches = recordSearches();
    renderApp("/tours?q=nile&destination=luxor&length=2-3&min_price=abc&sort=price_asc");

    await screen.findByRole("article");
    expect(searches).toEqual([
      {
        q: "nile",
        destination: "luxor",
        min_duration: "2",
        max_duration: "3",
        sort: "price_asc",
      },
    ]);
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Tours in Luxor");
    expect(screen.getByLabelText("What are you looking for?")).toHaveValue("nile");
  });

  it("puts chosen filters in the address, and back undoes them", async () => {
    const searches = recordSearches();
    const { user, router } = renderApp("/tours");
    await screen.findByRole("article");

    await within(filters()).findByRole("option", { name: "Luxor" });
    await user.selectOptions(within(filters()).getByLabelText("Destination"), "Luxor");
    await waitFor(() => expect(router.state.location.search).toBe("?destination=luxor"));
    await user.selectOptions(within(filters()).getByLabelText("Rating"), "4 and up");
    await waitFor(() =>
      expect(searches.at(-1)).toEqual({ destination: "luxor", min_rating: "4", sort: "newest" }),
    );

    await router.navigate(-1);
    await waitFor(() => expect(within(filters()).getByLabelText("Rating")).toHaveValue(""));
    expect(within(filters()).getByLabelText("Destination")).toHaveValue("luxor");
  });

  it("applies a price on Enter, and explains a range that can't match", async () => {
    const searches = recordSearches();
    const { user, router } = renderApp("/tours");
    await screen.findByRole("article");

    await user.type(within(filters()).getByLabelText("Lowest price"), "50{Enter}");
    await waitFor(() => expect(searches.at(-1)).toMatchObject({ min_price: "50" }));

    await user.type(within(filters()).getByLabelText("Highest price"), "20{Enter}");
    expect(
      await within(filters()).findByText("The highest price is below the lowest."),
    ).toBeInTheDocument();
    expect(router.state.location.search).toBe("?min_price=50");
  });

  it("removes one filter from its chip, or all of them", async () => {
    recordSearches();
    const { user, router } = renderApp(
      "/tours?destination=luxor&length=1&min_rating=4&features=hotel_pickup",
    );

    await user.click(await screen.findByRole("button", { name: "Remove filter: 1 day" }));
    await waitFor(() =>
      expect(router.state.location.search).toBe(
        "?destination=luxor&min_rating=4&features=hotel_pickup",
      ),
    );
    await user.click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
  });

  it("filters by features, and removes one of them from its chip", async () => {
    const asked: string[][] = [];
    recordSearches();
    server.use(
      tourFeatures,
      http.get(`${API}/tours`, ({ request }) => {
        asked.push(new URL(request.url).searchParams.getAll("features"));
        return HttpResponse.json(page([makeCard()]));
      }),
    );
    const { user, router } = renderApp("/tours?features=free_beer");
    await screen.findByRole("article");
    await user.click(await within(filters()).findByRole("checkbox", { name: "Private tour" }));
    await user.click(within(filters()).getByRole("checkbox", { name: "Hotel pickup" }));
    await waitFor(() => expect(asked.at(-1)).toEqual(["hotel_pickup", "private_tour"]));
    expect(router.state.location.search).toBe("?features=hotel_pickup&features=private_tour");

    await user.click(await screen.findByRole("button", { name: "Remove filter: Hotel pickup" }));
    await waitFor(() => expect(router.state.location.search).toBe("?features=private_tour"));
    expect(within(filters()).getByRole("checkbox", { name: "Private tour" })).toBeChecked();
    expect(within(filters()).getByRole("checkbox", { name: "Hotel pickup" })).not.toBeChecked();
    await user.click(within(filters()).getByRole("checkbox", { name: "Private tour" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
  });

  it("names a chosen feature when the list of features doesn't load", async () => {
    recordSearches();
    server.use(http.get(`${API}/tour-features`, () => apiError(422, "VALIDATION_ERROR")));
    renderApp("/tours?features=hotel_pickup");
    expect(
      await screen.findByRole("button", { name: "Remove filter: Hotel pickup" }),
    ).toBeInTheDocument();
    expect(within(filters()).getByRole("checkbox", { name: "Hotel pickup" })).toBeChecked();
  });

  it("keeps a destination that is no longer in the list", async () => {
    recordSearches();
    renderApp("/tours?destination=siwa-oasis");
    await screen.findByRole("article");
    expect(within(filters()).getByLabelText("Destination")).toHaveDisplayValue("Siwa oasis");
  });

  it("loads more tours and moves on to the first new one", async () => {
    server.use(
      http.get(`${API}/tours`, ({ request }) =>
        HttpResponse.json(
          new URL(request.url).searchParams.get("cursor") === "next"
            ? page([makeCard({ id: "t2", title: "Second page tour" })])
            : page([makeCard()], "next"),
        ),
      ),
    );
    const { user } = renderApp("/tours");

    await user.click(await screen.findByRole("button", { name: "Load more tours" }));
    const next = await screen.findByRole("link", { name: "Second page tour" });
    await waitFor(() => expect(next).toHaveFocus());
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Load more tours" })).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("2 tours");
  });

  it("keeps the loaded tours when the next page fails", async () => {
    server.use(
      http.get(`${API}/tours`, ({ request }) =>
        new URL(request.url).searchParams.has("cursor")
          ? apiError(500, "INTERNAL_ERROR")
          : HttpResponse.json(page([makeCard()], "next")),
      ),
    );
    const { user } = renderApp("/tours");
    await user.click(await screen.findByRole("button", { name: "Load more tours" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("req-123");
    expect(screen.getByRole("article")).toBeInTheDocument();
  });

  it("helps when nothing matches", async () => {
    const { user, router } = renderApp("/tours?q=atlantis");
    expect(
      await screen.findByRole("heading", { name: "No tours match your search" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show all tours" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(
      await screen.findByRole("heading", { name: "The first tours are on their way" }),
    ).toBeInTheDocument();
  });

  it("keeps the keyboard on the page when a filter goes away", async () => {
    recordSearches();
    const { user } = renderApp("/tours?destination=luxor&length=2-3&min_rating=4");
    await screen.findByRole("article");

    await user.click(screen.getByRole("button", { name: /^Remove filter: 2/ }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Remove filter: Rated 4 and up" })).toHaveFocus(),
    );
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Remove filter: Luxor" })).toHaveFocus(),
    );
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
  });

  it("says in the same status line that nothing matches", async () => {
    recordSearches();
    const { router } = renderApp("/tours");
    await screen.findByRole("article");
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("1 tour");

    server.use(http.get(`${API}/tours`, () => HttpResponse.json(page([]))));
    await router.navigate("/tours?q=moon");
    await waitFor(() => expect(status).toHaveTextContent("No tours match your search"));
    expect(status).toBeInTheDocument();
  });

  it("opens the filters in a panel on phones", async () => {
    recordSearches();
    const { user, router } = renderApp("/tours?length=1");
    await user.click(await screen.findByRole("button", { name: "Filters (1)" }));

    const panel = await screen.findByRole("dialog", { name: "Filters" });
    await user.selectOptions(within(panel).getByLabelText("Rating"), "3 and up");
    await user.click(within(panel).getByRole("button", { name: "Show tours" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(router.state.location.search).toBe("?length=1&min_rating=3");
  });

  it("keeps the panel open while its price is wrong, and applies a right one", async () => {
    recordSearches();
    const { user, router } = renderApp("/tours");
    await user.click(await screen.findByRole("button", { name: "Filters" }));
    const panel = await screen.findByRole("dialog", { name: "Filters" });
    const price = within(panel).getByLabelText("Lowest price");
    const show = within(panel).getByRole("button", { name: "Show tours" });

    await user.type(price, "abc");
    await user.click(show);
    expect(within(panel).getByText("Use a number, such as 50.")).toBeInTheDocument();

    await user.clear(price);
    await user.type(price, "50");
    await user.click(show);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(router.state.location.search).toBe("?min_price=50");
  });
});

describe("A search with a sentence", () => {
  const SENTENCE = "a family desert trip under $200 with hotel pickup";
  const ASK = `/tours?ask=${encodeURIComponent(SENTENCE).replaceAll("%20", "+")}`;
  const understood = makeAnswer({
    max_price: "200.00",
    group_size: 4,
    features: ["hotel_pickup", "family_friendly"],
    words: "desert",
  });
  const box = () => screen.getByLabelText("What are you looking for?");
  const chips = () =>
    screen
      .queryAllByRole("button", { name: /^Remove filter: / })
      .map((chip) => chip.getAttribute("aria-label")?.replace("Remove filter: ", ""));
  const status = () => screen.getByRole("status");

  function serve(answers: Parameters<typeof serveSearch>[0]) {
    const { asked, handler } = serveSearch(answers);
    const listed = recordSearches();
    server.use(tourFeatures, handler);
    return { asked, listed };
  }

  it("goes from the box into the address, and shows what was understood", async () => {
    const { asked } = serve({ [SENTENCE]: understood });
    const { user, router } = renderApp("/tours");
    await screen.findByRole("article");
    await user.type(box(), `  ${SENTENCE} {Enter}`);
    await waitFor(() =>
      expect(chips()).toEqual([
        "“desert”",
        "Up to $200",
        "4 travelers",
        "Hotel pickup",
        "Family friendly",
      ]),
    );
    expect(new URLSearchParams(router.state.location.search).get("ask")).toBe(SENTENCE);
    expect(box()).toHaveValue(SENTENCE);
    expect(asked).toHaveLength(1);
    expect(within(filters()).getByLabelText("Highest price")).toHaveValue("200");
    expect(within(filters()).getByRole("checkbox", { name: "Hotel pickup" })).toBeChecked();
  });

  it("goes on with the words and the other filters when one is removed, and back again", async () => {
    const { asked } = serve({ [SENTENCE]: understood });
    const { user, router } = renderApp(ASK);
    const chip = await screen.findByRole("button", { name: "Remove filter: 4 travelers" });
    chip.focus();
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(router.state.location.search).toBe(
        "?words=desert&max_price=200&features=hotel_pickup&features=family_friendly",
      ),
    );
    expect(screen.getByRole("button", { name: "Remove filter: Hotel pickup" })).toHaveFocus();
    await waitFor(() => expect(asked).toHaveLength(2));
    const sent = new URLSearchParams(asked[1]);
    expect(sent.get("words")).toBe("desert");
    expect(sent.has("q")).toBe(false);
    expect(sent.has("group_size")).toBe(false);
    expect(box()).toHaveValue("desert");

    await router.navigate(-1);
    await waitFor(() => expect(box()).toHaveValue(SENTENCE));
    expect(chips()).toContain("4 travelers");
    expect(asked).toHaveLength(2); // the sentence isn't read again
  });

  it("is the plain list again when everything is removed", async () => {
    const { listed } = serve({ "under $50": makeAnswer({ max_price: "50.00" }) });
    const { user, router } = renderApp("/tours?ask=under+%2450");
    await user.click(await screen.findByRole("button", { name: "Remove filter: Up to $50" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    await waitFor(() => expect(listed).toEqual([{ sort: "newest" }]));
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("keeps what was chosen when a sentence follows, and forgets what an old sentence said", async () => {
    const { asked } = serve({
      "nile cruise": makeAnswer({ category: "city-tours", max_price: "90.00", words: "nile" }),
    });
    const { user, router } = renderApp("/tours?category=city-tours&sort=price_asc");
    await screen.findByRole("article");
    await user.type(box(), "nile cruise{Enter}");
    await waitFor(() => expect(asked).toEqual(["category=city-tours&q=nile+cruise"]));
    expect(router.state.location.search).toBe("?ask=nile+cruise&category=city-tours");

    await user.click(await screen.findByRole("button", { name: "Remove filter: City Tours" }));
    await waitFor(() => expect(router.state.location.search).toBe("?words=nile&max_price=90"));
    await user.clear(box());
    await user.type(box(), "beach under $300{Enter}");
    await waitFor(() => expect(router.state.location.search).toBe("?ask=beach+under+%24300"));
  });

  it("changes a filter in the panel without reading the sentence again", async () => {
    const { asked } = serve({ [SENTENCE]: understood });
    const { user, router } = renderApp(ASK);
    await screen.findByRole("button", { name: "Remove filter: 4 travelers" });
    await user.selectOptions(within(filters()).getByLabelText("Destination"), "Luxor");
    await waitFor(() =>
      expect(router.state.location.search).toBe(
        "?words=desert&destination=luxor&max_price=200&group_size=4&features=hotel_pickup&features=family_friendly",
      ),
    );
    expect(asked.filter((query) => query.startsWith("q="))).toHaveLength(1);
  });

  it("sorts what was found in the browser", async () => {
    const { asked } = serve({
      desert: makeAnswer(
        { words: "desert" },
        {
          items: [
            makeFound({ id: "a", title: "Dear", price_per_person: "90.00" }),
            makeFound({ id: "b", title: "Cheap", price_per_person: "20.00" }),
          ],
        },
      ),
    });
    const { user, router } = renderApp("/tours?ask=desert");
    const titles = () =>
      screen.getAllByRole("article").map((card) => within(card).getByRole("heading").textContent);
    await screen.findByRole("link", { name: "Dear" });
    const sort = screen.getByLabelText("Sort by");
    expect(sort).toHaveDisplayValue("Best match");
    expect(within(sort).queryByRole("option", { name: "Most booked" })).toBeNull();
    expect(titles()).toEqual(["Dear", "Cheap"]);
    await user.selectOptions(sort, "Lowest price");
    await waitFor(() => expect(titles()).toEqual(["Cheap", "Dear"]));
    expect(router.state.location.search).toBe("?ask=desert&sort=price_asc");
    expect(asked).toHaveLength(1);
  });

  it("keeps the order of the old tours while the next search is on its way", async () => {
    const items = [
      makeFound({ id: "a", title: "Dear", price_per_person: "90.00" }),
      makeFound({ id: "b", title: "Cheap", price_per_person: "20.00" }),
    ];
    const { handler } = serveSearch({
      desert: makeAnswer({ words: "desert", max_price: "95.00" }, { items }),
      "": () => new Promise(() => undefined),
    });
    server.use(handler);
    const { user } = renderApp("/tours?ask=desert&sort=price_asc");
    await user.click(await screen.findByRole("button", { name: "Remove filter: Up to $95" }));
    await waitFor(() => expect(status()).toHaveTextContent("Searching"));
    const [first] = screen.getAllByRole("article");
    expect(first).toHaveTextContent("Cheap");
  });

  it("doesn't erase a price that is being typed when the answer comes", async () => {
    let answerNow: (() => void) | undefined;
    const wait = new Promise<void>((resolve) => (answerNow = resolve));
    serve({
      desert: async () => {
        await wait;
        return makeAnswer({ words: "desert", max_price: "200.00" });
      },
    });
    const { user, router } = renderApp("/tours?ask=desert");
    const lowest = within(await screen.findByRole("group", { name: "Filters" })).getByLabelText(
      "Lowest price",
    );
    await user.type(lowest, "50");
    answerNow?.();
    await screen.findByRole("button", { name: "Remove filter: Up to $200" });
    expect(lowest).toHaveValue("50");
    await user.type(lowest, "{Enter}");
    await waitFor(() =>
      expect(router.state.location.search).toBe("?words=desert&min_price=50&max_price=200"),
    );
  });

  it("says when there are more tours than it can show", async () => {
    const items = Array.from({ length: 50 }, (_, i) => makeFound({ id: `t${i}` }));
    serve({
      desert: makeAnswer({ words: "desert" }, { items }),
      luxor: makeAnswer({ destination: "luxor" }, { items }),
    });
    const { router } = renderApp("/tours?ask=desert");
    await waitFor(() => expect(status()).toHaveTextContent("The 50 best matches"));
    // Nothing was compared: these are the newest that fit.
    await router.navigate("/tours?ask=luxor");
    await waitFor(() => expect(status()).toHaveTextContent("Showing the first 50 tours"));
  });

  it("says what a provider hasn't confirmed", async () => {
    serve({
      [SENTENCE]: makeAnswer(
        { features: ["hotel_pickup"] },
        { items: [makeFound({ not_confirmed: ["hotel_pickup"] })] },
      ),
    });
    renderApp(ASK);
    expect(await screen.findByRole("article")).toHaveTextContent("Hotel pickup not confirmed");
  });

  it("says when these are only the closest tours, also to screen readers", async () => {
    serve({ "sushi in tokyo": makeAnswer({ words: "sushi" }, { closest_only: true }) });
    renderApp("/tours?ask=sushi+in+tokyo");
    await waitFor(() =>
      expect(status()).toHaveTextContent("No exact match. These are the closest tours."),
    );
  });

  it("says why a price in another currency was not used, also when nothing is found", async () => {
    const price = "Prices are in US dollars, so we didn't use the price in your search.";
    serve({
      egp: makeAnswer({ words: "trip", ignored: ["max_price", "min_price"] }),
      none: makeAnswer({ words: "trip", ignored: ["max_price"] }, { items: [] }),
      hotel: makeAnswer({ words: "5 star hotel", ignored: ["min_rating"] }),
      both: makeAnswer({ max_price: "200.00", ignored: ["max_price"] }),
    });
    const { router } = renderApp("/tours?ask=egp");
    await waitFor(() => expect(status()).toHaveTextContent(price));
    await router.navigate("/tours?ask=none");
    await screen.findByRole("heading", { name: "No tours match your search" });
    expect(screen.getByText(price)).toBeVisible();
    for (const other of ["hotel", "both"]) {
      await router.navigate(`/tours?ask=${other}`);
      await waitFor(() => expect(status()).toHaveTextContent("1 tour"));
      expect(status()).not.toHaveTextContent(price);
    }
  });

  it("shows the old tours while it searches, and never an answer that comes too late", async () => {
    let answerSlowly: (() => void) | undefined;
    const slow = new Promise<void>((resolve) => (answerSlowly = resolve));
    const named = (title: string) =>
      makeAnswer({ words: title }, { items: [makeFound({ title })] });
    serve({
      slow: async () => {
        await slow;
        return named("Slow tour");
      },
      quick: named("Quick tour"),
    });
    const { user } = renderApp("/tours");
    await screen.findByRole("link", { name: "Valley of the Kings Day Tour" });
    await user.type(box(), "slow{Enter}");
    await waitFor(() => expect(status()).toHaveTextContent("Searching"));
    expect(screen.getByRole("article")).toBeInTheDocument();
    expect(chips()).toEqual([]);
    await user.clear(box());
    await user.type(box(), "quick{Enter}");
    await screen.findByRole("link", { name: "Quick tour" });
    answerSlowly?.();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("link", { name: "Slow tour" })).toBeNull();
    expect(chips()).toEqual(["“Quick tour”"]);
  });

  it("says that it searches when somebody comes with a sentence", async () => {
    serve({ slow: () => new Promise(() => undefined) });
    renderApp("/tours?ask=slow&month=2027-03");
    await waitFor(() => expect(status()).toHaveTextContent("Searching"));
    expect(status().firstElementChild).not.toHaveClass("sr-only");
    expect(chips()).toEqual(["March 2027"]);
  });

  it("offers to try again, and the filters still work", async () => {
    server.use(http.get(`${API}/search/tours`, () => apiError(422, "VALIDATION_ERROR")));
    const { user, router } = renderApp("/tours?ask=desert&min_rating=4");
    expect(await screen.findByRole("alert")).toHaveTextContent("The tours didn't load");
    await user.click(screen.getByRole("button", { name: "Remove filter: Rated 4 and up" }));
    await waitFor(() => expect(router.state.location.search).toBe("?ask=desert"));
  });

  it("clears the text, and keeps the other filters", async () => {
    serve({ [SENTENCE]: understood });
    const { user, router } = renderApp(`${ASK}&month=2027-03`);
    await screen.findByRole("button", { name: "Remove filter: 4 travelers" });
    await user.clear(box());
    await user.type(box(), "{Enter}");
    await waitFor(() => expect(router.state.location.search).toBe("?month=2027-03"));
  });

  it("explains features as wishes", async () => {
    serve({ [SENTENCE]: understood });
    renderApp(ASK);
    await screen.findByRole("button", { name: "Remove filter: 4 travelers" });
    expect(within(filters()).getByText("Tours that confirm them come first")).toBeVisible();
  });
});
