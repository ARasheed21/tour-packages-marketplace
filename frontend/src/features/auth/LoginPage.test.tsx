import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, makeUser, tokenFor } from "@/test/handlers";
import { makeProfile } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Log in", () => {
  it("checks the fields before calling the API", async () => {
    const { user } = renderApp("/login");
    await user.click(await screen.findByRole("button", { name: "Log in" }));

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("explains wrong credentials", async () => {
    server.use(http.post(`${API}/auth/login`, () => apiError(401, "INVALID_CREDENTIALS")));
    const { user } = renderApp("/login");

    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong-password");
    await user.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The email or password is wrong.");
  });

  it("signs in and sends each role to its own page", async () => {
    const provider = makeUser({
      role: "provider",
      provider: { id: "p1", business_name: "Nile Trips", approval_status: "pending" },
    });
    let body: unknown;
    server.use(
      http.post(`${API}/auth/login`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(tokenFor(provider));
      }),
      http.get(`${API}/provider/profile`, () =>
        HttpResponse.json(makeProfile({ approval_status: "pending" })),
      ),
    );
    const { user, router } = renderApp("/login");

    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.type(screen.getByLabelText("Password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "Provider dashboard" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/provider");
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(body).toEqual({ email: "mona@example.com", password: "Passw0rd!" });
  });

  it("returns to the page the person was trying to open", async () => {
    server.use(http.post(`${API}/auth/login`, () => HttpResponse.json(tokenFor(makeUser()))));
    const { user, router } = renderApp("/account/profile");

    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.type(screen.getByLabelText("Password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "My profile" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/account/profile");
  });
});
