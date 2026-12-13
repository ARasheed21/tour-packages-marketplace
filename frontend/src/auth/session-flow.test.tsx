import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Session", () => {
  it("restores the session from the cookie after a reload", async () => {
    server.use(...signedInAs(makeUser({ name: "Mona Hassan" })));
    renderApp("/");

    expect(
      await screen.findByRole("button", { name: "Account menu for Mona Hassan" }),
    ).toBeInTheDocument();
    expect(within(screen.getByRole("banner")).queryByRole("link", { name: "Log in" })).toBeNull();
  });

  it("sends signed-out visitors of a protected page to log in, keeping where they were going", async () => {
    const { router } = renderApp("/account/profile");

    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe(`?next=${encodeURIComponent("/account/profile")}`);
  });

  it("keeps a traveler out of the admin pages", async () => {
    server.use(...signedInAs(makeUser({ role: "traveler" })));
    renderApp("/admin");

    expect(
      await screen.findByRole("heading", { name: "Not available for your account" }),
    ).toBeInTheDocument();
  });

  it("sends a signed-in person away from the login page", async () => {
    server.use(...signedInAs(makeUser({ role: "admin" })));
    const { router } = renderApp("/login");

    expect(await screen.findByRole("heading", { name: "Admin dashboard" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/admin");
  });

  it("logs out from the account menu", async () => {
    let loggedOut = false;
    server.use(
      // Listed first, so it answers instead of the default logout handler.
      http.post(`${API}/auth/logout`, () => {
        loggedOut = true;
        return new HttpResponse(null, { status: 204 });
      }),
      ...signedInAs(makeUser()),
    );
    const { user } = renderApp("/");

    await user.click(await screen.findByRole("button", { name: /Account menu/ }));
    const menu = await screen.findByRole("menu");
    await user.click(within(menu).getByRole("menuitem", { name: "Log out" }));

    expect(
      await within(screen.getByRole("banner")).findByRole("link", { name: "Log in" }),
    ).toBeInTheDocument();
    expect(loggedOut).toBe(true);
  });
});
