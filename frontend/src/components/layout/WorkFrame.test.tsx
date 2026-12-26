import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { adminPage, asAdmin, makeAdminProvider, makeAdminTour, serveList } from "@/test/admin";
import { API, page } from "@/test/handlers";
import { asProvider, makeProviderBooking, OWN_BOOKING_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const menu = (name: string) => within(screen.getByRole("navigation", { name }));

describe("The frame of the provider and admin pages", () => {
  it("marks the page, says what waits, and leaves out the public header and footer", async () => {
    server.use(
      http.get(`${API}/provider/bookings`, () =>
        HttpResponse.json(page([makeProviderBooking({ id: "1" }), makeProviderBooking()])),
      ),
      ...asProvider().handlers,
    );
    renderApp("/provider/profile");
    await screen.findByRole("heading", { level: 1, name: "Business profile" });
    const links = menu("Provider");
    expect(await links.findByRole("link", { name: "Bookings (2 waiting)" })).toHaveAttribute(
      "href",
      "/provider/bookings",
    );
    expect(links.getByRole("link", { current: "page" })).toHaveTextContent("Business profile");
    expect(links.getByRole("link", { name: "Dashboard" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: "View website" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("doesn't count requests for a business that isn't approved", async () => {
    let asked = 0;
    server.use(
      http.get(`${API}/provider/bookings`, () => {
        asked += 1;
        return HttpResponse.json(page([]));
      }),
      ...asProvider({ approval_status: "pending" }).handlers,
    );
    renderApp("/provider/profile");
    await screen.findByRole("heading", { level: 1, name: "Business profile" });
    expect(menu("Provider").getByRole("link", { name: "Bookings" })).toBeInTheDocument();
    expect(asked).toBe(0);
  });

  it("has every page behind More on phones, with what waits there", async () => {
    server.use(
      serveList("/admin/providers", () => adminPage([makeAdminProvider()], 120)).handler,
      serveList("/admin/tours", () => adminPage([makeAdminTour()], 3)).handler,
      serveList("/admin/users", () => adminPage([])).handler,
      ...asAdmin,
    );
    const { user, router } = renderApp("/admin/users");
    await screen.findByRole("heading", { level: 1, name: "Users" });
    const bar = menu("Admin, main pages");
    expect(await bar.findByRole("link", { name: "Tours (3 waiting)" })).toBeInTheDocument();
    const more = await bar.findByRole("button", { name: "More (120 waiting)" });
    expect(more).toHaveTextContent("99+");
    expect(more).toHaveAttribute("aria-current", "true"); // this page is behind it
    await user.click(more);
    const all = within(await screen.findByRole("dialog", { name: "All pages" }));
    expect(all.getByRole("link", { name: "Users" })).toHaveAttribute("aria-current", "page");
    await user.click(all.getByRole("link", { name: "Providers (120 waiting)" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/providers"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
  });

  it("keeps the menu when a page breaks", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    // An answer that no page expects.
    server.use(
      http.get(`${API}/admin/users/:id`, () => HttpResponse.json({ id: "u1" })),
      ...asAdmin,
    );
    renderApp(`/admin/users/${OWN_BOOKING_ID}`);
    expect(await screen.findByText("This page didn't load")).toBeInTheDocument();
    expect(menu("Admin").getByRole("link", { name: "Tours" })).toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("counts again after an answer", async () => {
    let waiting = [makeProviderBooking()];
    server.use(
      http.get(`${API}/provider/bookings`, () => HttpResponse.json(page(waiting))),
      http.get(`${API}/provider/bookings/:id`, () => HttpResponse.json(makeProviderBooking())),
      http.post(`${API}/provider/bookings/:id/accept`, () => {
        waiting = [];
        return HttpResponse.json(makeProviderBooking({ status: "accepted" }));
      }),
      ...asProvider().handlers,
    );
    const { user } = renderApp(`/provider/bookings/${OWN_BOOKING_ID}`);
    const accept = await screen.findByRole("button", { name: "Accept" });
    const links = menu("Provider");
    expect(await links.findByRole("link", { name: "Bookings (1 waiting)" })).toBeInTheDocument();
    await user.click(accept);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: /^Accept/ }),
    );
    expect(await links.findByRole("link", { name: "Bookings" })).toBeInTheDocument();
  });

  it("keeps the menu when the numbers don't load", async () => {
    server.use(
      http.get(`${API}/admin/providers`, () => HttpResponse.error()),
      serveList("/admin/users", () => adminPage([])).handler,
      ...asAdmin,
    );
    renderApp("/admin/users");
    await screen.findByRole("heading", { level: 1, name: "Users" });
    expect(menu("Admin").getByRole("link", { name: "Providers" })).toBeInTheDocument();
  });
});
