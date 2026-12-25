import { act, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { DESTINATIONS, makeCard } from "@/test/tours";

describe("Header", () => {
  it("leads to the places on the home page", async () => {
    server.use(
      http.get(`${API}/tours`, () => HttpResponse.json(page([makeCard()]))),
      http.get(`${API}/destinations`, () => HttpResponse.json(DESTINATIONS)),
    );
    const { user, router } = renderApp("/tours");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    await user.click(within(nav).getByRole("link", { name: "Destinations" }));
    expect(router.state.location.pathname + router.state.location.hash).toBe("/#destinations");
    const places = await screen.findByRole("region", { name: "Where do you want to go?" });
    expect(places).toHaveAttribute("id", "destinations");
  });

  it("marks only the page itself as the current one in the menu", async () => {
    const { user } = renderApp("/");
    await user.click(await screen.findByRole("button", { name: "Open menu" }));
    const menu = screen.getByRole("navigation", { name: "Mobile" });
    expect(
      within(menu)
        .getAllByRole("link")
        .filter((link) => link.getAttribute("aria-current"))
        .map((link) => link.textContent),
    ).toEqual(["Home"]);
  });

  it("knows when the page is at its top", () => {
    renderApp("/");
    const header = screen.getByRole("banner");
    expect(header).toHaveAttribute("data-top");
    window.scrollY = 300;
    try {
      act(() => void window.dispatchEvent(new Event("scroll")));
      expect(header).not.toHaveAttribute("data-top");
    } finally {
      window.scrollY = 0;
    }
  });
});
