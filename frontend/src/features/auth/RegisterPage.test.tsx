import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, makeUser, tokenFor } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

async function fillTraveler(user: ReturnType<typeof renderApp>["user"]) {
  await user.type(await screen.findByLabelText("Full name"), "Mona Hassan");
  await user.type(screen.getByLabelText("Email"), "mona@example.com");
  await user.type(screen.getByLabelText("Password"), "Passw0rd!");
}

describe("Create an account", () => {
  it("registers a traveler, signs them in and opens their bookings", async () => {
    let sent: unknown;
    server.use(
      http.post(`${API}/auth/register`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(makeUser(), { status: 201 });
      }),
      http.post(`${API}/auth/login`, () => HttpResponse.json(tokenFor(makeUser()))),
    );
    const { user, router } = renderApp("/register");

    await fillTraveler(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("heading", { name: "My bookings" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/account/bookings");
    expect(sent).toEqual({
      account_type: "traveler",
      name: "Mona Hassan",
      email: "mona@example.com",
      phone: null,
      password: "Passw0rd!",
    });
  });

  it("asks providers for their business, and requires its name", async () => {
    const { user } = renderApp("/register");
    await user.click(await screen.findByRole("radio", { name: /I offer tours/ }));

    await fillTraveler(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Enter your business name.")).toBeInTheDocument();
    expect(screen.getByText(/An admin reviews new providers/)).toBeInTheDocument();
  });

  it("opens on the provider form from the 'List your tours' link", async () => {
    renderApp("/register?as=provider");
    expect(await screen.findByLabelText("Business name")).toBeInTheDocument();
  });

  it("explains a taken email", async () => {
    server.use(http.post(`${API}/auth/register`, () => apiError(409, "EMAIL_ALREADY_REGISTERED")));
    const { user } = renderApp("/register");

    await fillTraveler(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/already an account/);
  });

  it("puts the API's field problems next to the field", async () => {
    server.use(
      http.post(`${API}/auth/register`, () =>
        apiError(422, "VALIDATION_ERROR", [
          { field: "email", reason: "This domain is not allowed." },
        ]),
      ),
    );
    const { user } = renderApp("/register");

    await fillTraveler(user);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("This domain is not allowed.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
