import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, page } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { makeCard } from "@/test/tours";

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
    await user.click(await screen.findByRole("link", { name: "Log in" }));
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
});
