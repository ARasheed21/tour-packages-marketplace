import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { comingMonths } from "@/lib/months";
import { API, apiError, makeUser, page, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { CATEGORIES, DESTINATIONS, makeCard } from "@/test/tours";

describe("Home", () => {
  it("searches from the bar at the top", async () => {
    server.use(http.get(`${API}/categories`, () => HttpResponse.json(CATEGORIES)));
    const { user, router } = renderApp("/");

    const search = screen.getByRole("search");
    await within(search).findByRole("option", { name: "City Tours" });
    await user.type(within(search).getByLabelText("What are you looking for?"), " nile cruise ");
    await user.selectOptions(within(search).getByLabelText("Type of tour"), "City Tours");
    const [month = ""] = comingMonths(3).slice(-1);
    await user.selectOptions(within(search).getByLabelText("Month"), month);
    await user.click(within(search).getByRole("button", { name: "Search" }));

    await screen.findByRole("heading", { level: 1, name: /tours/i });
    expect(router.state.location.pathname).toBe("/tours");
    expect(router.state.location.search).toBe(
      `?ask=nile+cruise&category=city-tours&month=${month}`,
    );
  });

  it("shows featured and newest tours, and links destinations to their tours", async () => {
    server.use(
      http.get(`${API}/tours`, ({ request }) => {
        const featured = new URL(request.url).searchParams.get("featured") === "true";
        return HttpResponse.json(
          page([
            featured
              ? makeCard({ title: "Nile Cruise", is_featured: true })
              : makeCard({ id: "t2", title: "Food Walk" }),
          ]),
        );
      }),
      http.get(`${API}/destinations`, () => HttpResponse.json(DESTINATIONS)),
    );
    renderApp("/");

    const featured = await screen.findByRole("region", { name: "Featured tours" });
    expect(
      await within(featured).findByRole("link", { name: "See the tour: Nile Cruise" }),
    ).toBeInTheDocument();
    const newest = screen.getByRole("region", { name: "New tours" });
    expect(await within(newest).findByRole("link", { name: "Food Walk" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Luxor.*Egypt/ })).toHaveAttribute(
      "href",
      "/tours?destination=luxor",
    );
  });

  it("shows places with a photo of a tour there, and asks only for the photos it is missing", async () => {
    const asked: string[] = [];
    const cairo = { id: "d2", name: "Cairo", slug: "cairo", country_code: "EG" };
    const photo = (url: string) => ({
      id: "i9",
      media_id: "m-i9",
      url,
      urls: { large: url },
      alt_text: null,
      sort_order: 0,
    });
    server.use(
      http.get(`${API}/tours`, ({ request }) => {
        const place = new URL(request.url).searchParams.get("destination");
        if (place) asked.push(place);
        return HttpResponse.json(
          page([
            place
              ? makeCard({
                  destination: cairo,
                  cover_image: photo("https://images.example/c.webp"),
                })
              : makeCard({ cover_image: photo("https://images.example/l.webp") }),
          ]),
        );
      }),
      http.get(`${API}/destinations`, () =>
        HttpResponse.json([
          ...DESTINATIONS,
          { ...cairo, description: null, status: "active" as const },
        ]),
      ),
    );
    renderApp("/");
    const places = await screen.findByRole("region", { name: "Where do you want to go?" });
    const tile = await within(places).findByRole("link", { name: /Cairo.*Egypt/ });
    await waitFor(() =>
      expect(tile.querySelector("img")?.src).toBe("https://images.example/c.webp"),
    );
    expect(
      within(places)
        .getByRole("link", { name: /Luxor.*Egypt/ })
        .querySelector("img")?.src,
    ).toBe("https://images.example/l.webp");
    expect(asked).toEqual(["cairo"]);
  });

  it("puts the places with a photo first", async () => {
    server.use(
      http.get(`${API}/tours`, () => HttpResponse.json(page([makeCard()]))),
      http.get(`${API}/destinations`, () =>
        HttpResponse.json([
          { ...DESTINATIONS[0], id: "d0", name: "Aswan", slug: "aswan" },
          ...DESTINATIONS,
        ]),
      ),
    );
    renderApp("/");
    const places = await screen.findByRole("region", { name: "Where do you want to go?" });
    const [first] = await within(places).findAllByRole("link");
    expect(first).toHaveTextContent("Luxor");
  });

  it.each(["no tours", "tours that fail", "no places"])(
    "has a place for the menu's link to lead to with %s",
    async (what) => {
      server.use(
        http.get(`${API}/tours`, () =>
          what === "tours that fail"
            ? apiError(500, "INTERNAL_ERROR")
            : HttpResponse.json(page(what === "no tours" ? [] : [makeCard()])),
        ),
      );
      renderApp("/");
      await screen.findByText(
        what === "no tours"
          ? "The first tours are on their way"
          : what === "no places"
            ? "How booking works"
            : "The tours didn't load",
      );
      await waitFor(() =>
        expect(screen.queryByRole("region", { name: /want to go/ })).not.toBeInTheDocument(),
      );
      expect(document.getElementById("destinations")).toBeInTheDocument();
    },
  );

  it("shows four places as pictures and the others as links", async () => {
    server.use(
      http.get(`${API}/tours`, () => HttpResponse.json(page([makeCard()]))),
      http.get(`${API}/destinations`, () =>
        HttpResponse.json(
          Array.from({ length: 6 }, (_, i) => ({
            ...DESTINATIONS[0],
            id: `d${i}`,
            name: `Place ${i}`,
            slug: `place-${i}`,
          })),
        ),
      ),
    );
    renderApp("/");
    const places = await screen.findByRole("region", { name: "Where do you want to go?" });
    expect(await within(places).findAllByRole("link", { name: /Egypt/ })).toHaveLength(4);
    expect(within(places).getByRole("link", { name: "Place 5" })).toHaveAttribute(
      "href",
      "/tours?destination=place-5",
    );
  });

  it("keeps every featured tour when there is more than one", async () => {
    server.use(
      http.get(`${API}/tours`, () =>
        HttpResponse.json(
          page(["One", "Two", "Three"].map((title, i) => makeCard({ id: `t${i}`, title }))),
        ),
      ),
    );
    renderApp("/");
    const featured = await screen.findByRole("region", { name: "Featured tours" });
    expect(await within(featured).findAllByRole("article")).toHaveLength(3);
    expect(within(featured).getByRole("link", { name: "See the tour: One" })).toBeInTheDocument();
  });

  it("invites visitors to list tours, but not people who have an account", async () => {
    const { unmount } = renderApp("/");
    const invite = await screen.findByRole("region", { name: "Do you run tours?" });
    expect(within(invite).getByRole("link", { name: "List your tours" })).toHaveAttribute(
      "href",
      "/register?as=provider",
    );
    unmount();
    server.use(...signedInAs(makeUser()));
    renderApp("/");
    // Not even before the session is known.
    expect(screen.queryByRole("region", { name: "Do you run tours?" })).not.toBeInTheDocument();
    await screen.findByRole("button", { name: /Account menu/ });
    expect(screen.queryByRole("region", { name: "Do you run tours?" })).not.toBeInTheDocument();
  });

  it('calls a tour without reviews "New"', async () => {
    server.use(
      http.get(`${API}/tours`, () =>
        HttpResponse.json(
          page([
            makeCard({ title: "Food Walk", review_count: 0 }),
            makeCard({ id: "t2", title: "Nile Cruise", review_count: 4, average_rating: "4.50" }),
          ]),
        ),
      ),
    );
    renderApp("/");
    const newest = await screen.findByRole("region", { name: "New tours" });
    const [walk, cruise] = await within(newest).findAllByRole("article");
    expect(walk).toHaveTextContent("New, no reviews yet");
    expect(cruise).not.toHaveTextContent("New");
    expect(cruise).toHaveTextContent("Rated 4.5 out of 5, 4 reviews");
  });

  it("says so when there are no tours yet", async () => {
    renderApp("/");
    expect(await screen.findByText("The first tours are on their way")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Featured tours" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Where do you want to go?" }),
    ).not.toBeInTheDocument();
  });

  it("offers to try again when the tours don't load", async () => {
    let working = false;
    server.use(
      http.get(`${API}/tours`, () =>
        working
          ? HttpResponse.json(page([makeCard({ title: "Food Walk" })]))
          : apiError(500, "INTERNAL_ERROR"),
      ),
    );
    const { user } = renderApp("/");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("req-123");
    working = true;
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect((await screen.findAllByRole("link", { name: "Food Walk" })).length).toBeGreaterThan(0);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
