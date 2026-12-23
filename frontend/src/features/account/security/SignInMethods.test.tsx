import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import { API, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const initialize = vi.fn();
vi.mock("@/features/auth/google/gis", () => ({
  GOOGLE_CLIENT_ID: "client-id",
  loadGoogle: () => Promise.resolve({ initialize, renderButton: vi.fn() }),
}));

const none = { has_password: true, google: null, google_available: true };

describe("Sign-in methods", () => {
  it("connects Google with the password typed again", async () => {
    let sent: unknown;
    server.use(
      ...signedInAs(makeUser()),
      http.get(`${API}/auth/identities`, () => HttpResponse.json(none)),
      http.get(`${API}/auth/google/nonce`, () => HttpResponse.json({ nonce: "n-1" })),
      http.post(`${API}/auth/identities/google`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          ...none,
          google: {
            email: "mona@gmail.com",
            linked_at: "2026-12-24T00:00:00Z",
            last_used_at: null,
          },
        });
      }),
    );
    const { user } = renderApp("/account/profile");

    await user.click(await screen.findByRole("button", { name: "Connect" }));
    expect(screen.queryByTestId("google-button")).toBeNull();
    await user.type(screen.getByLabelText("Your password"), "S3cret-pass");
    await waitFor(() => {
      expect(initialize).toHaveBeenCalled();
    });
    const options = initialize.mock.lastCall?.[0] as {
      callback: (r: { credential?: string }) => void;
    };
    options.callback({ credential: "id-token" });

    expect(await screen.findByText(/mona@gmail.com/)).toBeInTheDocument();
    expect(sent).toEqual({ credential: "id-token", password: "S3cret-pass" });
  });

  it("does not offer Google to admins", async () => {
    server.use(
      ...signedInAs(makeUser({ role: "admin" })),
      http.get(`${API}/auth/identities`, () => HttpResponse.json(none)),
    );
    renderApp("/account/profile");
    expect(await screen.findByText("Email and password")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect" })).toBeNull();
  });
});
