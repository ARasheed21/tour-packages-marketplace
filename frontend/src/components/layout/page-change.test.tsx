import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { adminPage, asAdmin, serveList } from "@/test/admin";
import { API, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { makeCard, makeTour } from "@/test/tours";

const announced = () => document.querySelector("[data-page-announcer]");

describe("Moving to another page", () => {
  beforeEach(() => {
    server.use(http.get(`${API}/tours`, () => HttpResponse.json(page([makeCard()]))));
  });

  it("starts the keyboard at the new page and says its name", async () => {
    const { user } = renderApp("/");
    await screen.findByRole("heading", { level: 1 });
    expect(document.body).toHaveFocus();
    expect(announced()).toBeEmptyDOMElement(); // a browser reads the first page itself

    const [tours] = screen.getAllByRole("link", { name: "Tours" });
    if (!tours) throw new Error("no link");
    await user.click(tours);
    await screen.findByRole("heading", { level: 1, name: "Tours" });
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
    expect(announced()).toHaveTextContent("Tours");
  });

  it("leaves the focus where the new page put it", async () => {
    const { user } = renderApp("/");
    const banner = within(screen.getByRole("banner"));
    await user.click(await banner.findByRole("link", { name: "Log in" }));
    const email = await screen.findByLabelText("Email");
    await waitFor(() => expect(announced()).toHaveTextContent("Log in"));
    expect(email).toHaveFocus();
  });

  it("leaves the focus alone when only the filters change", async () => {
    const { router } = renderApp("/tours");
    await screen.findByRole("article");
    const box = screen.getByLabelText("Place or tour");
    box.focus();
    await router.navigate("/tours?q=nile");
    await waitFor(() => expect(box).toHaveValue("nile"));
    expect(box).toHaveFocus();
    expect(announced()).toBeEmptyDOMElement();
  });

  it("says the name again when the next page has the same one", async () => {
    server.use(...asAdmin, serveList("/admin/tours", () => adminPage([])).handler);
    const { user, router } = renderApp("/admin/tours");
    await screen.findByRole("heading", { level: 1, name: "Tours" });
    await user.click(within(screen.getByRole("banner")).getByRole("link", { name: "Tours" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/tours"));
    await waitFor(() => expect(announced()).toHaveTextContent(/^Tours$/));
    const said = announced()?.firstChild;

    await router.navigate("/admin/tours");
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/tours"));
    await waitFor(() => expect(announced()?.firstChild).not.toBe(said));
    expect(announced()).toHaveTextContent(/^Tours$/);
  });

  it("takes the focus out of an area's own menu", async () => {
    server.use(
      ...asAdmin,
      serveList("/admin/tours", () => adminPage([])).handler,
      serveList("/admin/users", () => adminPage([])).handler,
    );
    const { user } = renderApp("/admin/tours");
    await screen.findByRole("heading", { level: 1, name: "Tours" });
    await user.click(within(screen.getByRole("main")).getByRole("link", { name: "Users" }));
    await screen.findByRole("heading", { level: 1, name: "Users" });
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
  });

  it("stays put when only the address of a tour gets corrected", async () => {
    const tour = makeTour();
    server.use(
      http.get(`${API}/tours/${tour.id}`, () => HttpResponse.json(tour)),
      http.get(`${API}/tours/${tour.id}/dates`, () => HttpResponse.json([])),
      http.get(`${API}/tours/${tour.id}/reviews`, () => HttpResponse.json(page([]))),
    );
    const { router } = renderApp(`/tours/${tour.id}/an-old-name`);
    const link = within(await screen.findByRole("banner")).getByRole("link", { name: "Tours" });
    link.focus();
    await waitFor(() => expect(router.state.location.pathname).toContain(tour.slug));
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(link).toHaveFocus();
    expect(announced()).toBeEmptyDOMElement();

    // The next change is a real one again.
    await router.navigate("/tours");
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
    expect(announced()).toHaveTextContent("Tours");
  });
});
