import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { formatMoment } from "@/lib/format";
import { API, apiError, page } from "@/test/handlers";
import { makeMedia } from "@/test/media";
import { makePayoutRow, makeReceipt, makeReceiptLine, PAYOUT_ID } from "@/test/payouts";
import { asProvider } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const PATH = `/provider/payouts/${PAYOUT_ID}`;
const ONE = `${API}/provider/payouts/${PAYOUT_ID}`;

function serve(receipt = makeReceipt()) {
  server.use(http.get(ONE, () => HttpResponse.json(receipt)));
}

describe("Payouts of a provider", () => {
  beforeEach(() => server.use(...asProvider().handlers));

  it("lists the transfers", async () => {
    server.use(
      http.get(`${API}/provider/payouts`, () =>
        HttpResponse.json(page([makePayoutRow({ mode: "test", bookings: 2 })])),
      ),
    );
    renderApp("/provider/payouts");
    const row = await screen.findByRole("article");
    expect(row).toHaveTextContent(/EGP\s4,500 for 2 bookings, test, no real money/);
    expect(within(row).getByRole("link", { name: "Payout PO-2027-0001" })).toHaveAttribute(
      "href",
      PATH,
    );
  });

  it("explains an empty list", async () => {
    server.use(http.get(`${API}/provider/payouts`, () => HttpResponse.json(page([]))));
    renderApp("/provider/payouts");
    expect(await screen.findByText("No payouts yet")).toBeInTheDocument();
  });

  it("shows what was saved with the receipt", async () => {
    serve(
      makeReceipt({
        total: "3600.00",
        lines: [
          makeReceiptLine(),
          makeReceiptLine({
            booking_id: "01a26999-1111-7222-8333-4444aaaabbbb",
            tour_date: null,
            outcome: "no_show",
            correction: true,
            kept: "-1000.00",
            commission: "-100.00",
            share: "-900.00",
          }),
        ],
        proof: makeMedia("m1", {
          purpose: "payout_proof",
          urls: { file: "https://bank.test/transfer.pdf" },
        }),
      }),
    );
    renderApp(PATH);
    const paper = await screen.findByRole("region", { name: "Payout receipt PO-2027-0001" });
    expect(paper).toHaveTextContent("Ending in 0002");
    expect(paper).toHaveTextContent("TT-77");
    expect(paper).toHaveTextContent(/Total sent EGP\s3,600/);
    expect(paper).not.toHaveTextContent("No real money");
    const [, , correction] = within(paper).getAllByRole("row");
    expect(correction).toHaveTextContent(/no-show, no\. AAAABBBBCorrection/);
    expect(correction).toHaveTextContent(/-EGP\s900/);
    expect(within(paper).getByRole("link", { name: /Open the file/ })).toHaveAttribute(
      "href",
      "https://bank.test/transfer.pdf",
    );
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    screen.getByRole("button", { name: "Print or save as PDF" }).click();
    expect(print).toHaveBeenCalledOnce();
  });

  it("confirms that the money arrived", async () => {
    serve();
    const answered = makeReceipt({ status: "confirmed", answered_at: "2027-01-07T10:00:00Z" });
    server.use(
      http.post(`${ONE}/confirm`, () => {
        serve(answered);
        return HttpResponse.json(answered);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "The money arrived" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(/only when EGP\s4,500 is in your bank/);
    await user.click(screen.getByRole("button", { name: "Yes, it arrived" }));
    expect(
      await screen.findByText(`Confirmed by Nile Trips ${formatMoment("2027-01-07T10:00:00Z")}`),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report a problem" })).not.toBeInTheDocument();
  });

  it("reports a problem, and shows what our team answered", async () => {
    serve();
    let sent: unknown;
    server.use(
      http.post(`${ONE}/report-problem`, async ({ request }) => {
        sent = await request.json();
        const reported = makeReceipt({ status: "problem", problem_note: "Only half came." });
        serve(reported);
        return HttpResponse.json(reported);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Report a problem" }));
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(screen.getByText("Write what is wrong.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("What is wrong?"), "Only half came.");
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Only half came.")).toBeInTheDocument();
    expect(sent).toEqual({ note: "Only half came." });
    // It can still arrive.
    expect(screen.getByRole("button", { name: "The money arrived" })).toBeInTheDocument();
  });

  it("marks a cancelled test receipt", async () => {
    serve(
      makeReceipt({
        status: "cancelled",
        mode: "test",
        cancelled_at: "2027-01-06T10:00:00Z",
        cancel_reason: "The bank sent it back.",
      }),
    );
    renderApp(PATH);
    expect(await screen.findByText("The bank sent it back.")).toBeInTheDocument();
    const paper = screen.getByRole("region", { name: /Payout receipt/ });
    expect(paper).toHaveTextContent("Test. No real money was sent.");
    expect(paper).toHaveTextContent("This receipt doesn't count any more.");
    expect(screen.queryByRole("button", { name: "The money arrived" })).not.toBeInTheDocument();
  });

  it("explains an address without a payout", async () => {
    server.use(http.get(ONE, () => apiError(404, "NOT_FOUND")));
    renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "We couldn't find this payout" }),
    ).toBeInTheDocument();
  });
});
