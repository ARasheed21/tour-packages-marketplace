import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { CATEGORIES, DESTINATIONS, makeCard } from "@/test/tours";

describe("Home", () => {
  it("searches from the bar at the top", async () => {
    server.use(http.get(`${API}/categories`, () => HttpResponse.json(CATEGORIES)));
    const { user, router } = renderApp("/");

    const search = screen.getByRole("search");
    await within(search).findByRole("option", { name: "City Tours" });
    await user.type(within(search).getByLabelText("Place or tour"), " nile cruise ");
    await user.selectOptions(within(search).getByLabelText("Type of tour"), "City Tours");
    await user.click(within(search).getByRole("button", { name: "Search" }));

    await screen.findByRole("heading", { level: 1, name: /tours/i });
    expect(router.state.location.pathname).toBe("/tours");
    expect(router.state.location.search).toBe("?q=nile+cruise&category=city-tours");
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
    expect(await within(featured).findByRole("link", { name: "Nile Cruise" })).toBeInTheDocument();
    const newest = screen.getByRole("region", { name: "New tours" });
    expect(await within(newest).findByRole("link", { name: "Food Walk" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Luxor.*Egypt/ })).toHaveAttribute(
      "href",
      "/tours?destination=luxor",
    );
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
    expect(screen.queryByRole("region", { name: "Destinations" })).not.toBeInTheDocument();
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
