import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { formatMoment } from "@/lib/format";
import { API, apiError, page } from "@/test/handlers";
import { asProvider, makeBalance, makeEarning } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const PATH = "/provider/earnings";
const IBAN = "EG380019000500000000263180002";
const DETAILS = {
  last4: "0002",
  changed_at: "2026-12-22T10:00:00Z",
  paused_until: "2026-12-25T10:00:00Z",
};

function serve(balance = makeBalance(), earnings = [makeEarning()]) {
  const asked: string[] = [];
  server.use(
    http.get(`${API}/provider/balance`, () => HttpResponse.json(balance)),
    http.get(`${API}/provider/earnings`, ({ request }) => {
      const state = new URL(request.url).searchParams.get("state");
      asked.push(state ?? "all");
      return HttpResponse.json(page(earnings.filter((one) => !state || one.state === state)));
    }),
  );
  return asked;
}

const figure = (name: string) => screen.getByText(name, { selector: "dt" }).parentElement;

describe("Earnings", () => {
  it("shows where the money stands, and when it is ready", async () => {
    server.use(...asProvider().handlers);
    const waiting = makeEarning();
    const asked = serve(
      makeBalance({
        mode: "test",
        waiting: "4500.00",
        ready: "2250.50",
        next_ready_at: waiting.ready_at,
      }),
      [
        waiting,
        makeEarning({
          id: "e2",
          state: "ready",
          outcome: "cancelled",
          kept: "2500.55",
          commission: "250.05",
          share: "2250.50",
        }),
      ],
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText("Test mode.")).toBeInTheDocument();
    expect(figure("Ready for payout")).toHaveTextContent(/EGP\s2,250\.50/);
    expect(figure("Waiting")).toHaveTextContent(formatMoment(waiting.ready_at));
    expect(screen.queryByText("On hold", { selector: "dt" })).not.toBeInTheDocument();
    expect(screen.getByText(/ready for payout 14 days after/)).toBeInTheDocument();

    const [first, second] = await screen.findAllByRole("article");
    expect(first).toHaveTextContent(`Ready ${formatMoment(waiting.ready_at)}`);
    expect(first).not.toHaveTextContent("kept");
    expect(second).toHaveTextContent(/Cancelled .*Paid EGP\s5,000, kept EGP\s2,500\.55/);

    await user.click(screen.getByRole("link", { name: "On hold" }));
    expect(await screen.findByText("No bookings here")).toBeInTheDocument();
    expect(asked).toEqual(["all", "on_hold"]);
  });

  it("says when more was paid than is due, or a part is still open", async () => {
    server.use(...asProvider().handlers);
    serve(makeBalance({ ready: "-900.00", paid_out: "4500.00" }), [
      makeEarning({ state: "ready", kept: "4000.00", share: "3600.00", left: "-900.00" }),
      makeEarning({ id: "e2", state: "ready", left: "250.00" }),
      makeEarning({ id: "e3", state: "paid_out", left: "0.00" }),
    ]);
    renderApp(PATH);
    const [over, part, done] = await screen.findAllByRole("article");
    expect(over).toHaveTextContent(/EGP\s900 more before the refund/);
    expect(part).toHaveTextContent(/EGP\s250 of your share is still to be paid out/);
    expect(done).toHaveTextContent("Paid out");
    expect(done).not.toHaveTextContent("still to be");
    expect(figure("Ready for payout")).toHaveTextContent("The next payout is smaller");
  });

  it("explains an empty page", async () => {
    server.use(...asProvider().handlers);
    serve(makeBalance({ mode: null, wait_days: 0 }), []);
    renderApp(PATH);
    expect(await screen.findByText("No earnings yet")).toBeInTheDocument();
    expect(screen.getByText(/as soon as the booking ends/)).toBeInTheDocument();
  });

  it("saves a bank account, and never shows it again", async () => {
    server.use(...asProvider().handlers);
    serve();
    let sent: unknown;
    server.use(
      http.put(`${API}/provider/payout-details`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(makeBalance({ payout_details: DETAILS }));
      }),
    );
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Account holder"), "Nile Trips LLC");
    await user.type(screen.getByLabelText("Bank"), "Banque Misr");
    await user.type(screen.getByLabelText("IBAN"), "EG38 0019 0005 0000 0000 2631 8000 3");
    await user.type(screen.getByLabelText("Your password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Save bank account" }));
    expect(await screen.findByText(/This IBAN isn't right/)).toBeInTheDocument();
    expect(sent).toBeUndefined();

    await user.type(screen.getByLabelText("IBAN"), "{Backspace}2");
    await user.click(screen.getByRole("button", { name: "Save bank account" }));
    const done = await screen.findByText(/Your bank account is saved/);
    expect(done.closest("[tabindex]")).toHaveFocus();
    expect(sent).toMatchObject({
      account_holder: "Nile Trips LLC",
      bank_name: "Banque Misr",
      password: "Passw0rd!",
    });
    expect(screen.getByText("Account ending in 0002")).toBeInTheDocument();
    const section = screen.getByRole("region", { name: "Bank account for payouts" });
    expect(section).toHaveTextContent(formatMoment(DETAILS.paused_until));
    expect(section).not.toHaveTextContent("Banque Misr");
    expect(screen.queryByLabelText("IBAN")).not.toBeInTheDocument();
    // Changing it starts from nothing.
    await user.click(screen.getByRole("button", { name: "Change bank account" }));
    expect(screen.getByLabelText("IBAN")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("IBAN")).not.toBeInTheDocument();
  });

  it("shows what the API says about the account", async () => {
    server.use(...asProvider().handlers);
    serve();
    server.use(
      http.put(`${API}/provider/payout-details`, () => apiError(409, "PAYOUT_DETAILS_UNAVAILABLE")),
    );
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Account holder"), "Nile Trips LLC");
    await user.type(screen.getByLabelText("Bank"), "Banque Misr");
    await user.type(screen.getByLabelText("IBAN"), IBAN);
    await user.click(screen.getByRole("button", { name: "Save bank account" }));
    expect(await screen.findByText("Enter your password.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Your password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Save bank account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("right now");
    expect(screen.getByLabelText("IBAN")).toHaveValue(IBAN);

    server.use(http.put(`${API}/provider/payout-details`, () => apiError(403, "WRONG_PASSWORD")));
    await user.click(screen.getByRole("button", { name: "Save bank account" }));
    expect(await screen.findByText("The password is wrong.")).toBeInTheDocument();
    expect(screen.getByLabelText("IBAN")).toHaveValue(IBAN);
  });

  it.each([
    ["the platform can't keep it", "approved", false],
    ["the business is suspended", "suspended", true],
  ] as const)("has no form while %s", async (_, approval_status, can_save_details) => {
    server.use(...asProvider({ approval_status }).handlers);
    serve(makeBalance({ can_save_details, payout_details: DETAILS, on_hold: "10.00" }));
    renderApp(PATH);
    const section = await screen.findByRole("region", { name: "Bank account for payouts" });
    expect(within(section).queryByRole("button")).not.toBeInTheDocument();
    await waitFor(() => expect(figure("On hold")).toHaveTextContent(/EGP\s10/));
  });
});
