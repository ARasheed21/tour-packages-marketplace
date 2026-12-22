import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { adminPage, asAdmin, makeAdminProvider, PROVIDER_ID, serveList } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { makeBalance } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const PATH = `/admin/providers/${PROVIDER_ID}`;
const PROVIDER_API = `${API}/admin/providers/${PROVIDER_ID}`;

function serveProvider(overrides: Parameters<typeof makeAdminProvider>[0] = {}) {
  const state = { provider: makeAdminProvider(overrides) };
  server.use(http.get(PROVIDER_API, () => HttpResponse.json(state.provider)));
  return state;
}

describe("Providers", () => {
  beforeEach(() => server.use(...asAdmin));

  it("searches and filters, and keeps both in the address", async () => {
    const { asked, handler } = serveList("/admin/providers", () =>
      adminPage([makeAdminProvider()], 12),
    );
    server.use(handler);
    const { user, router } = renderApp("/admin/providers");
    expect(await screen.findByText("12 providers")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nile Trips" })).toHaveAttribute("href", PATH);
    await user.type(screen.getByRole("searchbox", { name: "Search providers" }), " nile {Enter}");
    expect(screen.getByRole("searchbox")).toHaveFocus();
    await user.click(screen.getByRole("link", { name: "Suspended" }));
    await waitFor(() => expect(router.state.location.search).toBe("?q=nile&status=suspended"));
    await waitFor(() => expect(asked).toEqual(["", "q=nile", "approval_status=suspended&q=nile"]));
  });

  it("leads out of filters that match nothing", async () => {
    server.use(
      serveList("/admin/providers", (q) =>
        q.has("q") ? adminPage([]) : adminPage([makeAdminProvider()]),
      ).handler,
    );
    const { user } = renderApp("/admin/providers?q=xyz");
    await user.click(await screen.findByRole("link", { name: "Show all providers" }));
    expect(await screen.findByText("1 provider")).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveValue("");
  });

  it("approves a provider", async () => {
    const state = serveProvider();
    server.use(
      http.post(`${PROVIDER_API}/approve`, () => {
        state.provider = { ...state.provider, approval_status: "approved" };
        return HttpResponse.json(state.provider);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(await screen.findByRole("button", { name: "Approve provider" }));
    expect(await screen.findByRole("button", { name: "Suspend" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(document.body).not.toHaveFocus();
    expect(document.activeElement).toHaveTextContent("Approved");
  });

  it("needs a reason to turn a provider down", async () => {
    const state = serveProvider();
    let body: unknown;
    server.use(
      http.post(`${PROVIDER_API}/reject`, async ({ request }) => {
        body = await request.json();
        state.provider = {
          ...state.provider,
          approval_status: "rejected",
          rejection_reason: "No license.",
        };
        return HttpResponse.json(state.provider);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Turn down" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Turn down provider" }));
    expect(await dialog.findByText("Write what is missing.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Reason"), "No license.");
    await user.click(dialog.getByRole("button", { name: "Turn down provider" }));
    expect(await screen.findByText("No license.")).toBeInTheDocument();
    expect(body).toEqual({ reason: "No license." });
  });

  it("leads to the account that has to be reactivated first", async () => {
    serveProvider({
      approval_status: "suspended",
      user: { id: "u-p", name: "Omar Fathy", email: "omar@example.com", status: "suspended" },
    });
    renderApp(PATH);
    expect(await screen.findByText(/Omar Fathy's account is suspended/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the account" })).toHaveAttribute(
      "href",
      "/admin/users/u-p",
    );
    expect(screen.queryByRole("button", { name: "Lift suspension" })).not.toBeInTheDocument();
  });

  it("says so when the account was suspended meanwhile", async () => {
    serveProvider({ approval_status: "suspended" });
    server.use(http.post(`${PROVIDER_API}/approve`, () => apiError(409, "ACCOUNT_SUSPENDED")));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Lift suspension" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Lift suspension" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Reactivate Omar Fathy's account");
  });

  it("switches online payments on, and back when it isn't saved", async () => {
    const state = serveProvider({ approval_status: "approved" });
    const sent: unknown[] = [];
    server.use(
      http.put(`${PROVIDER_API}/online-payments`, async ({ request }) => {
        const body = (await request.json()) as { enabled: boolean };
        sent.push(body);
        if (!body.enabled) return apiError(500, "INTERNAL_ERROR");
        state.provider = { ...state.provider, online_payments: body.enabled };
        return HttpResponse.json(state.provider);
      }),
    );
    const { user } = renderApp(PATH);
    const toggle = await screen.findByRole("switch", { name: "Travelers pay new bookings online" });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);
    await waitFor(() => expect(toggle).toBeEnabled());
    expect(toggle).toBeChecked();
    await user.click(toggle);
    expect(await screen.findByRole("alert")).toHaveTextContent("wasn't saved");
    expect(toggle).toBeChecked();
    expect(sent).toEqual([{ enabled: true }, { enabled: false }]);
  });

  it("explains an address without a provider", async () => {
    renderApp("/admin/providers/nonsense");
    expect(
      await screen.findByRole("heading", { name: "We couldn't find this provider" }),
    ).toBeInTheDocument();
  });

  it("shows the whole bank account only when somebody asks", async () => {
    serveProvider({ approval_status: "approved" });
    const details = {
      last4: "0002",
      changed_at: "2026-12-22T10:00:00Z",
      paused_until: "2026-12-25T10:00:00Z",
    };
    let looks = 0;
    server.use(
      http.get(`${PROVIDER_API}/balance`, () =>
        HttpResponse.json(makeBalance({ ready: "4500.00", payout_details: details })),
      ),
      http.post(`${PROVIDER_API}/payout-details/reveal`, () => {
        looks += 1;
        return looks === 1
          ? apiError(409, "PAYOUT_DETAILS_UNAVAILABLE")
          : HttpResponse.json({
              account_holder: "Nile Trips LLC",
              bank_name: "Banque Misr",
              iban: "EG380019000500000000263180002",
            });
      }),
    );
    const { user } = renderApp(PATH);
    const section = await screen.findByRole("region", { name: "Online earnings" });
    expect(await within(section).findByText(/EGP\s4,500/)).toBeInTheDocument();
    expect(section).toHaveTextContent("ending in 0002");
    expect(looks).toBe(0);
    const show = within(section).getByRole("button", { name: "Show the whole account" });
    await user.click(show);
    expect(await within(section).findByRole("alert")).toHaveTextContent("right now");
    await user.click(show);
    expect(await within(section).findByText("EG380019000500000000263180002")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Hide the account" }));
    expect(section).not.toHaveTextContent("EG38");
    expect(looks).toBe(2);
  });
});
