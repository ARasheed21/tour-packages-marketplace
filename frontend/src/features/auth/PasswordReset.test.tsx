import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Password reset", () => {
  it("sends the code and says so without revealing whether the account exists", async () => {
    server.use(
      http.post(`${API}/auth/forgot-password`, () =>
        HttpResponse.json({ detail: "accepted" }, { status: 202 }),
      ),
    );
    const { user } = renderApp("/forgot-password");

    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.click(screen.getByRole("button", { name: "Send reset code" }));

    expect(await screen.findByText(/If an account exists for/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "I have a code" })).toBeInTheDocument();
  });

  it("checks that the two passwords match", async () => {
    const { user } = renderApp("/reset-password");

    await user.type(await screen.findByLabelText("Reset code"), "123456");
    await user.type(screen.getByLabelText("New password"), "NewPassw0rd!");
    await user.type(screen.getByLabelText("Repeat new password"), "Different1!");
    await user.click(screen.getByRole("button", { name: "Save new password" }));

    expect(await screen.findByText("The passwords don't match.")).toBeInTheDocument();
  });

  it("sets the new password with the code", async () => {
    let sent: unknown;
    server.use(
      http.post(`${API}/auth/reset-password`, async ({ request }) => {
        sent = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderApp("/reset-password");

    await user.type(await screen.findByLabelText("Reset code"), "123456");
    await user.type(screen.getByLabelText("New password"), "NewPassw0rd!");
    await user.type(screen.getByLabelText("Repeat new password"), "NewPassw0rd!");
    await user.click(screen.getByRole("button", { name: "Save new password" }));

    expect(await screen.findByText(/Your new password is set/)).toBeInTheDocument();
    expect(sent).toEqual({ token: "123456", new_password: "NewPassw0rd!" });
  });

  it("explains a wrong or expired code", async () => {
    server.use(http.post(`${API}/auth/reset-password`, () => apiError(422, "INVALID_RESET_TOKEN")));
    const { user } = renderApp("/reset-password");

    await user.type(await screen.findByLabelText("Reset code"), "000000");
    await user.type(screen.getByLabelText("New password"), "NewPassw0rd!");
    await user.type(screen.getByLabelText("Repeat new password"), "NewPassw0rd!");
    await user.click(screen.getByRole("button", { name: "Save new password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/wrong, already used or expired/);
  });
});
