import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import {
  adminPage,
  asAdmin,
  makeAdminBooking,
  makeAdminPayment,
  makeAdminProvider,
  makeAdminTour,
  makeRefund,
  PROVIDER_ID,
  serveList,
  TRAVELER_ID,
} from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { OWN_BOOKING_ID, TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type AdminPayment = ReturnType<typeof makeAdminPayment>;
type Booking = ReturnType<typeof makeAdminBooking>;
const PATH = `/admin/bookings/${OWN_BOOKING_ID}`;

/** The booking page, and what the API is asked to make of the booking. */
function serveBooking(overrides: Partial<Booking>) {
  let booking = makeAdminBooking(overrides);
  const sent: unknown[] = [];
  server.use(
    http.get(`${API}/admin/bookings/${OWN_BOOKING_ID}`, () => HttpResponse.json(booking)),
    http.patch(`${API}/admin/bookings/${OWN_BOOKING_ID}`, async ({ request }) => {
      const body = (await request.json()) as {
        status?: Booking["status"];
        reason?: string;
        hold?: false;
      };
      sent.push(body);
      booking = {
        ...booking,
        status: body.status ?? booking.status,
        cancellation_reason: body.reason ?? null,
        completion_held: false,
        completion_hold_note: null,
      };
      return HttpResponse.json(booking);
    }),
  );
  return sent;
}

describe("Bookings for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  describe("The payment of a booking that is paid online", () => {
    const url = `${API}/admin/bookings/${OWN_BOOKING_ID}/payment`;

    /** The payment, and what the API is asked to do with its refunds. */
    function servePayment(overrides: Partial<AdminPayment> = {}) {
      const state = { payment: makeAdminPayment(overrides), sent: [] as unknown[] };
      serveBooking({ status: "cancelled", payment_required: true });
      server.use(
        http.get(url, () => HttpResponse.json(state.payment)),
        http.post(`${API}/admin/payments/p1/refunds`, async ({ request }) => {
          state.sent.push(await request.json());
          state.payment = makeAdminPayment({
            left: "5305.50",
            refunds: [makeRefund({ amount: "1000.00", reason: "admin", note: "They were ill" })],
          });
          return HttpResponse.json(state.payment);
        }),
        http.post(`${API}/admin/payments/refunds/:id/:what`, ({ params }) => {
          state.sent.push(params.what);
          const status = params.what === "retry" ? "due" : "closed";
          state.payment = makeAdminPayment({ refunds: [makeRefund({ status })] });
          return HttpResponse.json(state.payment);
        }),
      );
      return state;
    }

    it("shows the numbers that find it at the payment company", async () => {
      serveBooking({ status: "cancelled", payment_required: true });
      server.use(http.get(url, () => apiError(404, "NOT_FOUND")));
      const { unmount } = renderApp(PATH);
      expect(await screen.findByText("Nobody has tried to pay yet.")).toBeInTheDocument();
      unmount();

      servePayment();
      renderApp(PATH);
      expect(await screen.findByText("Nothing went back.")).toBeInTheDocument();
      const main = screen.getByRole("main");
      for (const text of ["Test, no real money", "EGP 6,305.50", "1 USD = 48.5 EGP", "10%"])
        expect(main).toHaveTextContent(text);
      expect(main).toHaveTextContent("Paid. Order 4778239, transaction 2556706");
    });

    it("refunds an amount, once, with a reason", async () => {
      const state = servePayment();
      const { user } = renderApp(PATH);
      await user.click(await screen.findByRole("button", { name: "Refund" }));
      const dialog = within(screen.getByRole("dialog"));
      const amount = dialog.getByLabelText("Amount in EGP");
      const send = dialog.getByRole("button", { name: "Send refund" });
      await user.type(amount, "7000");
      await user.click(send);
      expect(await dialog.findByText("That is more than what is left.")).toBeInTheDocument();
      expect(dialog.getByText("Write why it is refunded.")).toBeInTheDocument();
      await user.clear(amount);
      await user.type(amount, "1,000");
      expect(await dialog.findByText(/Enter an amount/)).toBeInTheDocument();
      expect(state.sent).toEqual([]);

      await user.clear(amount);
      await user.type(amount, "1000");
      await user.type(dialog.getByLabelText("Reason"), "They were ill");
      await user.click(send);
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(state.sent).toEqual([{ amount: "1000", left: "6305.50", reason: "They were ill" }]);
      const payment = screen.getByRole("region", { name: "Online payment" });
      expect(payment).toHaveTextContent("EGP 1,000. On its way");
      expect(payment).toHaveTextContent("Reason: They were ill");
      expect(payment).toHaveTextContent("Left to refundEGP 5,305.50");
    });

    it("shows what is left when somebody else has refunded meanwhile", async () => {
      const state = servePayment();
      const { user } = renderApp(PATH);
      await user.click(await screen.findByRole("button", { name: "Refund" }));
      const dialog = within(screen.getByRole("dialog"));
      state.payment = makeAdminPayment({ left: "300.00" });
      server.use(
        http.post(`${API}/admin/payments/p1/refunds`, () => apiError(409, "REFUND_LEFT_CHANGED")),
      );
      await user.type(dialog.getByLabelText("Amount in EGP"), "1000");
      await user.type(dialog.getByLabelText("Reason"), "Again");
      await user.click(dialog.getByRole("button", { name: "Send refund" }));
      expect(await dialog.findByRole("alert")).toHaveTextContent("Another refund was made");
      expect(await dialog.findByText(/At most EGP\s300\./)).toBeInTheDocument();
    });

    it.each([
      ["Try again", "Try again", "retry", "On its way"],
      ["I solved it myself", "Close refund", "finish", "Returned another way"],
    ])("lets an admin decide on one that is stuck: %s", async (open, confirm, what, after) => {
      const stuck = makeRefund({
        status: "needs_attention",
        problem: "refused_422",
        tries: 5,
      });
      const state = servePayment({ needs_attention: "refund_failed", refunds: [stuck] });
      const { user } = renderApp(PATH);
      expect(await screen.findByRole("alert")).toHaveTextContent("needs your decision");
      expect(screen.getByText("The payment company refused it (refused 422).")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: open }));
      await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: confirm }));
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(state.sent).toEqual([what]);
      const payment = screen.getByRole("region", { name: "Online payment" });
      expect(payment).toHaveTextContent(after);
      expect(screen.queryByRole("button", { name: open })).not.toBeInTheDocument();
    });
  });

  it("narrows the list down by tour, provider, date and state", async () => {
    const { asked, handler } = serveList("/admin/bookings", () => adminPage([makeAdminBooking()]));
    server.use(
      handler,
      http.get(`${API}/admin/tours/${TOUR_ID}`, () => HttpResponse.json(makeAdminTour())),
      http.get(`${API}/admin/providers/${PROVIDER_ID}`, () =>
        HttpResponse.json(makeAdminProvider()),
      ),
    );
    const { user, router } = renderApp(
      `/admin/bookings?tour=${TOUR_ID}&provider=${PROVIDER_ID}&from=2026-02-31`,
    );
    expect(
      await screen.findByText("Bookings of Valley of the Kings, Nile Trips"),
    ).toBeInTheDocument();
    const row = await screen.findByRole("article");
    for (const text of ["Mona Hassan", "Nile Trips"]) expect(row).toHaveTextContent(text);

    await user.type(screen.getByLabelText("Tour date from"), "2026-12-01");
    await user.tab();
    await user.click(screen.getByRole("link", { name: "Accepted" }));
    await user.click(screen.getByRole("link", { name: "Show all" }));
    await waitFor(() =>
      expect(asked).toEqual([
        `provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}`,
        `provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}&date_from=2026-12-01`,
        `status=accepted&provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}&date_from=2026-12-01`,
        "status=accepted&date_from=2026-12-01",
      ]),
    );
    expect(router.state.location.search).toBe("?from=2026-12-01&status=accepted");
  });

  it("cancels a booking with a reason that both sides read", async () => {
    const sent = serveBooking({ status: "accepted", contact_phone: "+20 100 000 0000" });
    const { user } = renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "Mona Hassan, 2 travelers" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nile Trips" })).toHaveAttribute(
      "href",
      `/admin/providers/${PROVIDER_ID}`,
    );
    expect(screen.getByRole("link", { name: "Mona Hassan" })).toHaveAttribute(
      "href",
      `/admin/users/${TRAVELER_ID}`,
    );
    expect(screen.queryByRole("button", { name: "Mark as completed" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel booking" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await dialog.findByText("Write why it is cancelled.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Reason"), "The boat broke down.");
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await screen.findByText("The boat broke down.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
    expect(sent).toEqual([{ status: "cancelled", reason: "The boat broke down." }]);
  });

  it("shows a cancellation without a penalty as such", async () => {
    serveBooking({
      status: "cancelled",
      cancelled_by: "admin",
      penalty_percent: 0,
      penalty_amount: "0.00",
    });
    renderApp(PATH);
    const details = await screen.findByRole("region", { name: "Details" });
    expect(details).toHaveTextContent("Cancelled byOur team");
    expect(details).toHaveTextContent("PenaltyNone");
  });

  it("completes a trip that took place", async () => {
    const sent = serveBooking({
      status: "accepted",
      date: "2026-01-10",
      starts_at: "2026-01-10T07:00:00Z",
    });
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Mark as completed" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Mark as completed" }));
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    expect(sent).toEqual([{ status: "completed" }]);
  });

  it("shows a traveler's problem report and can end it", async () => {
    const sent = serveBooking({
      status: "accepted",
      starts_at: "2026-01-10T07:00:00Z",
      completion_held: true,
      completion_hold_note: "Nobody was at the meeting point.",
    });
    const { user } = renderApp(PATH);
    expect(await screen.findByText("Nobody was at the meeting point.")).toBeInTheDocument();
    expect(screen.getByText(/reported a problem, so this doesn't complete/)).toBeInTheDocument();
    // An admin may also mark it as a no-show or complete it while it is held.
    expect(screen.getByRole("button", { name: "Mark no-show" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Release hold" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Release hold" }),
    );
    await waitFor(() => expect(sent).toEqual([{ hold: false }]));
    await waitFor(() =>
      expect(screen.queryByText("Nobody was at the meeting point.")).not.toBeInTheDocument(),
    );
  });

  it("narrows the list down to who cancelled", async () => {
    const { asked, handler } = serveList("/admin/bookings", () => adminPage([makeAdminBooking()]));
    server.use(handler);
    const { user, router } = renderApp("/admin/bookings?status=accepted");
    const select = await screen.findByLabelText("Cancelled by");
    await user.selectOptions(select, "The provider");
    // Only cancelled bookings have somebody who cancelled, so another status would find nothing.
    await waitFor(() => expect(asked.at(-1)).toBe("status=cancelled&cancelled_by=provider"));
    expect(router.state.location.search).toBe("?status=cancelled&by=provider");
    await user.click(screen.getByRole("link", { name: "Completed" }));
    await waitFor(() => expect(asked.at(-1)).toBe("status=completed"));
    expect(screen.getByLabelText("Cancelled by")).toHaveValue("");
  });

  it("lists the bookings that need attention", async () => {
    const { asked, handler } = serveList("/admin/bookings", () => adminPage([makeAdminBooking()]));
    server.use(handler);
    const { user } = renderApp("/admin/bookings");
    await user.click(await screen.findByRole("link", { name: "Needs attention" }));
    await waitFor(() => expect(asked.at(-1)).toBe("held=true"));
  });
});
