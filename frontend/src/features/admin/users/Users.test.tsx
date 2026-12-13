import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { ADMIN_ID, adminPage, asAdmin, serveList, TRAVELER_ID } from "@/test/admin";
import { API, makeUser } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const mona = makeUser({ id: TRAVELER_ID });

function serveUser(overrides: Partial<typeof mona> = {}) {
  const state = { user: { ...mona, ...overrides } };
  const sent: unknown[] = [];
  server.use(
    http.get(`${API}/admin/users/${state.user.id}`, () => HttpResponse.json(state.user)),
    http.patch(`${API}/admin/users/${state.user.id}/status`, async ({ request }) => {
      const body = (await request.json()) as { status: "active" | "suspended" };
      sent.push(body);
      state.user = { ...state.user, status: body.status };
      return HttpResponse.json(state.user);
    }),
  );
  return sent;
}

describe("Users", () => {
  beforeEach(() => server.use(...asAdmin));

  it("filters by role and state", async () => {
    const { asked, handler } = serveList("/admin/users", () => adminPage([mona]));
    server.use(handler);
    const { user } = renderApp("/admin/users");
    expect(await screen.findByRole("link", { name: "Mona Hassan" })).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Travelers" }));
    await user.selectOptions(screen.getByLabelText("State"), "Suspended");
    await waitFor(() =>
      expect(asked).toEqual(["", "role=traveler", "role=traveler&status=suspended"]),
    );
  });

  it("suspends an account and lets it back in", async () => {
    const sent = serveUser();
    const { user } = renderApp(`/admin/users/${TRAVELER_ID}`);
    await user.click(await screen.findByRole("button", { name: "Suspend" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Reason/), "Spam");
    await user.click(dialog.getByRole("button", { name: "Suspend account" }));
    await user.click(await screen.findByRole("button", { name: "Reactivate" }));
    await user.click(await screen.findByRole("button", { name: "Reactivate account" }));
    expect(await screen.findByRole("button", { name: "Suspend" })).toBeInTheDocument();
    expect(sent).toEqual([
      { status: "suspended", reason: "Spam" },
      { status: "active", reason: null },
    ]);
  });

  it("says what happens to the business of a provider", async () => {
    const provider = { id: "p1", business_name: "Nile Trips" };
    serveUser({ role: "provider", provider: { ...provider, approval_status: "pending" } });
    const { user } = renderApp(`/admin/users/${TRAVELER_ID}`);
    await user.click(await screen.findByRole("button", { name: "Suspend" }));
    expect(await screen.findByRole("dialog")).not.toHaveTextContent("The business is suspended");
  });

  it("doesn't offer to suspend the admin's own account", async () => {
    serveUser({ id: ADMIN_ID, role: "admin", name: "Ahmed Admin" });
    renderApp(`/admin/users/${ADMIN_ID}`);
    expect(await screen.findByText(/This is your own account/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspend" })).not.toBeInTheDocument();
  });
});
