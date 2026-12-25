import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, makeUser, signedInAs, tokenFor } from "@/test/handlers";
import { makeProfile } from "@/test/provider";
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

  it("asks again for public data that was old, once it knows who is there", async () => {
    let signIn = () => {};
    const restored = new Promise<void>((resolve) => (signIn = resolve));
    const asked: (string | null)[] = [];
    server.use(
      http.post(`${API}/auth/refresh`, async () => {
        await restored;
        return HttpResponse.json(tokenFor(makeUser()));
      }),
      http.get(`${API}/categories`, ({ request }) => {
        const who = request.headers.get("Authorization");
        asked.push(who);
        return HttpResponse.json([], { headers: who ? {} : { "X-Edge-Cache": "STALE" } });
      }),
    );
    renderApp("/");
    await waitFor(() => expect(asked).toEqual([null]));
    signIn();
    await waitFor(() => expect(asked).toEqual([null, "Bearer access-1"]), { timeout: 1_000 });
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

  it("sends a person to their own page when the remembered page is for another role", async () => {
    const provider = makeUser({
      role: "provider",
      provider: { id: "p1", business_name: "Nile Trips", approval_status: "pending" },
    });
    server.use(
      http.post(`${API}/auth/login`, () => HttpResponse.json(tokenFor(provider))),
      http.get(`${API}/provider/profile`, () =>
        HttpResponse.json(makeProfile({ approval_status: "pending" })),
      ),
    );
    // A traveler's page, opened while signed out: the login page remembers it.
    const { user, router } = renderApp("/account/bookings");

    await user.type(await screen.findByLabelText("Email"), "nile@example.com");
    await user.type(screen.getByLabelText("Password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "Provider dashboard" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/provider");
  });

  it("forgets personal data on logging out, and keeps the public tours", async () => {
    server.use(...signedInAs(makeUser()));
    const { user, queryClient } = renderApp("/tours");
    await user.click(await screen.findByRole("button", { name: /Account menu/ }));
    await screen.findByRole("heading", { name: "The first tours are on their way" });
    queryClient.setQueryData(["bookings"], ["mine"]);

    await user.click(
      within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Log out" }),
    );

    await within(screen.getByRole("banner")).findByRole("link", { name: "Log in" });
    expect(queryClient.getQueryData(["bookings"])).toBeUndefined();
    expect(queryClient.getQueriesData({ queryKey: ["tours", "search"] })).toHaveLength(1);
  });

  it("goes to the home page after logging out of a protected page", async () => {
    server.use(...signedInAs(makeUser()));
    const { user, router } = renderApp("/account/bookings");

    await user.click(await screen.findByRole("button", { name: /Account menu/ }));
    const menu = await screen.findByRole("menu");
    await user.click(within(menu).getByRole("menuitem", { name: "Log out" }));

    await within(screen.getByRole("banner")).findByRole("link", { name: "Log in" });
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/");
    });
    expect(router.state.location.search).toBe("");
  });
});
