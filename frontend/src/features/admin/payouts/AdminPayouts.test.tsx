import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import { adminPage, asAdmin, PROVIDER_ID, serveList } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { serveMedia } from "@/test/media";
import {
  makeAdminPayout,
  makeDraft,
  makePayoutRow,
  makeReceiptLine,
  PAYOUT_ID,
} from "@/test/payouts";
import { makeBalance } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const PAYOUTS = `${API}/admin/payouts`;
const ONE = `${PAYOUTS}/${PAYOUT_ID}`;
const PATH = `/admin/payouts/${PAYOUT_ID}`;
const PREPARE = `/admin/payouts/prepare/${PROVIDER_ID}`;

type Ready = components["schemas"]["ReadyLinesOut"];

function serveReady(overrides: Partial<Ready> = {}) {
  const ready: Ready = {
    provider_id: PROVIDER_ID,
    name: "Nile Trips",
    mode: "live",
    currency: "EGP",
    items: [
      { ...makeReceiptLine({ correction: true, share: "-900.10" }), earning_id: "e0" },
      { ...makeReceiptLine({ tour_title: "Felucca", share: "4500.30" }), earning_id: "e1" },
      { ...makeReceiptLine({ tour_title: "Desert", share: "1000.00" }), earning_id: "e2" },
    ],
    payout_details: { last4: "0002", changed_at: "2026-12-01T10:00:00Z", paused_until: null },
    ...overrides,
  };
  server.use(http.get(`${PAYOUTS}/ready/${PROVIDER_ID}`, () => HttpResponse.json(ready)));
}

function serve(payout: components["schemas"]["AdminPayoutOut"]) {
  server.use(
    http.get(ONE, () => HttpResponse.json(payout)),
    http.get(`${API}/admin/providers/${PROVIDER_ID}/balance`, () =>
      HttpResponse.json(makeBalance()),
    ),
  );
}

/** Answers a POST under the payout, and has the page find the same afterwards. */
function answer(action: string, payout: components["schemas"]["AdminPayoutOut"]) {
  const sent: unknown[] = [];
  server.use(
    http.post(`${ONE}/${action}`, async ({ request }) => {
      sent.push(await request.json().catch(() => null));
      serve(payout);
      return HttpResponse.json(payout);
    }),
  );
  return sent;
}

describe("Payouts for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  it("says who can be paid", async () => {
    server.use(
      http.get(`${PAYOUTS}/ready`, () =>
        HttpResponse.json({
          currency: "EGP",
          items: [
            { provider_id: PROVIDER_ID, name: "Nile Trips", total: "9000.00", bookings: 2 },
            { provider_id: "p2", name: "Desert Fox", total: "-900.00", bookings: 1 },
          ],
        }),
      ),
    );
    renderApp("/admin/payouts");
    const [first, second] = await screen.findAllByRole("article");
    expect(first).toHaveTextContent(/EGP\s9,000 for 2 bookings/);
    expect(within(first as HTMLElement).getByRole("link")).toHaveAttribute("href", PREPARE);
    expect(second).toHaveTextContent("Nothing to send yet");
  });

  it("filters the payouts", async () => {
    const { handler, asked } = serveList("/admin/payouts", () =>
      adminPage([
        makePayoutRow({ status: "draft", number: null, transfer_date: null, stale: true }),
      ]),
    );
    server.use(
      http.get(`${PAYOUTS}/ready`, () => HttpResponse.json({ currency: "EGP", items: [] })),
      handler,
    );
    const { user } = renderApp("/admin/payouts");
    expect(await screen.findByText("Nobody has to be paid now")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Needs attention" }));
    expect(await screen.findByRole("article")).toHaveTextContent("Waiting for over a week");
    expect(screen.getByRole("link", { name: "Nile Trips, draft" })).toHaveAttribute("href", PATH);
    await user.click(screen.getByRole("link", { name: "Drafts" }));
    await waitFor(() => expect(asked.at(-1)).toBe("status=draft"));
    expect(asked[0]).toBe("needs_attention=true");
  });

  it("prepares the chosen bookings, never without what was overpaid", async () => {
    serveReady();
    serve(makeDraft());
    let sent: unknown;
    server.use(
      http.post(PAYOUTS, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(makeDraft(), { status: 201 });
      }),
    );
    const { user } = renderApp(PREPARE);
    expect(await screen.findByText(/^EGP\s4,600\.20$/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Valley/ })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /Desert/ }));
    expect(screen.getByText(/^EGP\s3,600\.20$/)).toBeInTheDocument();
    expect(screen.getByText("Total for 2 bookings")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Prepare payout" }));
    expect(await screen.findByRole("heading", { name: "Draft payout" })).toBeInTheDocument();
    expect(sent).toEqual({ provider_id: PROVIDER_ID, earning_ids: ["e0", "e1"] });
  });

  it("doesn't pay without an account, or less than nothing", async () => {
    serveReady({ payout_details: null });
    const { user } = renderApp(PREPARE);
    expect(await screen.findByRole("alert")).toHaveTextContent("hasn't given a bank account");
    expect(screen.getByRole("button", { name: "Prepare payout" })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /Desert/ }));
    await user.click(screen.getByRole("checkbox", { name: /Felucca/ }));
    expect(screen.getByText(/There is nothing to send yet/)).toBeInTheDocument();
  });

  it("needs no account in test mode, and says when something changed", async () => {
    serveReady({ mode: "test", payout_details: null });
    server.use(http.post(PAYOUTS, () => apiError(409, "PAYOUT_CHANGED")));
    const { user } = renderApp(PREPARE);
    expect(await screen.findByText("Test mode.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Prepare payout" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Look at it again");
  });

  it("makes the receipt, with the bank's confirmation sent once", async () => {
    serve(makeDraft());
    const media = serveMedia();
    server.use(...media.handlers);
    const sent: unknown[] = [];
    server.use(
      http.post(`${ONE}/issue`, async ({ request }) => {
        sent.push(await request.json());
        if (sent.length === 1) return apiError(422, "TRANSFER_DATE_INVALID");
        serve(makeAdminPayout());
        return HttpResponse.json(makeAdminPayout());
      }),
    );
    const { user } = renderApp(PATH);
    const make = await screen.findByRole("button", { name: /^Make the receipt for EGP\s4,500$/ });
    await user.click(make);
    expect(screen.getByText(/Enter the number that your bank gave/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Bank reference"), " TT-77 ");
    await user.upload(
      screen.getByLabelText(/The bank's confirmation/),
      new File(["%PDF-"], "transfer.pdf", { type: "application/pdf" }),
    );
    await user.click(make);
    expect(await screen.findByRole("alert")).toHaveTextContent("60 days");
    await user.click(make);
    expect(
      await screen.findByRole("region", { name: "Payout receipt PO-2027-0001" }),
    ).toBeInTheDocument();
    expect(media.state.sent).toEqual(["media-1"]);
    expect(sent[1]).toMatchObject({
      bank_reference: "TT-77",
      proof_id: "media-1",
      already_sent: false,
    });
  });

  it("asks what to do when the draft is out of date", async () => {
    const change = { total_now: "3600.00", bookings: 1, account: true };
    serve(makeDraft({ change, stale: true }));
    const issued = answer("issue", makeAdminPayout());
    const { user } = renderApp(PATH);
    expect(await screen.findByText(/bring EGP\s3,600 now, not EGP\s4,500/)).toBeInTheDocument();
    expect(screen.getByText(/another bank account now/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Bank reference"), "TT-77");
    await user.click(screen.getByRole("button", { name: /^Make the receipt/ }));
    expect(await screen.findByText(/or confirm that the money was sent/)).toBeInTheDocument();
    expect(issued).toEqual([]);
    await user.click(screen.getByRole("checkbox", { name: /already sent/ }));
    await user.click(screen.getByRole("button", { name: /^Make the receipt/ }));
    await waitFor(() => expect(issued).toHaveLength(1));
    expect(issued[0]).toMatchObject({ already_sent: true, proof_id: null });
  });

  it("brings a draft up to date", async () => {
    serve(makeDraft({ change: { total_now: "3600.00", bookings: 1, account: false } }));
    answer("refresh", makeDraft({ total: "3600.00" }));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Bring up to date" }));
    expect(
      await screen.findByRole("button", { name: /^Make the receipt for EGP\s3,600$/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Something changed/)).not.toBeInTheDocument();
  });

  it.each([
    [{ settled: 2, not_settled: 0, unknown: 0 }, "live", /of 2 of 2 payments\.$/],
    [{ settled: 1, not_settled: 1, unknown: 1 }, "live", /nothing about 1\..*your own money/],
    [{ settled: 0, not_settled: 0, unknown: 2 }, "live", /Paymob doesn't say/],
    [{ settled: 0, not_settled: 1, unknown: 0 }, "test", /normal in test mode/],
  ] as const)("asks Paymob whether it sent the money: %o", async (found, mode, text) => {
    serve(makeDraft({ mode }));
    server.use(http.post(`${ONE}/settlement`, () => HttpResponse.json(found)));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Ask Paymob" }));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("gives up a draft without a reason", async () => {
    serve(makeDraft());
    const sent = answer("cancel", makeDraft({ status: "cancelled" }));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Give up this draft" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Give up this draft" }));
    expect(await screen.findByText(/This draft was given up/)).toBeInTheDocument();
    expect(sent).toEqual([{ reason: null }]);
  });

  it("answers a problem, or cancels the receipt with a reason", async () => {
    serve(makeAdminPayout({ status: "problem", problem_note: "Only half came." }));
    const answered = answer("solve", makeAdminPayout({ solved_note: "Look again tomorrow." }));
    const cancelled = answer("cancel", makeAdminPayout({ status: "cancelled" }));
    const { user } = renderApp(PATH);
    expect(await screen.findByText("Only half came.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Answer the provider" }));
    await user.type(screen.getByLabelText("Your answer"), "Look again tomorrow.");
    await user.click(screen.getByRole("button", { name: "Send answer" }));
    await waitFor(() => expect(answered).toEqual([{ note: "Look again tomorrow." }]));
    await user.click(await screen.findByRole("button", { name: "Cancel this receipt" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel this receipt" }));
    expect(within(dialog).getByText("Write why it is cancelled.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Reason"), "It came back.");
    await user.click(within(dialog).getByRole("button", { name: "Cancel this receipt" }));
    expect(await screen.findByText(/This receipt doesn't count any more/)).toBeInTheDocument();
    expect(cancelled).toEqual([{ reason: "It came back." }]);
  });
});
