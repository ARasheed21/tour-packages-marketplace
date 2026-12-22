import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { formatDate } from "@/lib/format";
import { leaveTo } from "@/lib/leave";
import { BOOKING_ID, makeBooking } from "@/test/bookings";
import { API, apiError, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { Booking, BookingPayment, BookingRefund } from "./api";

vi.mock("@/lib/leave", () => ({ leaveTo: vi.fn() }));

const PATH = `/account/bookings/${BOOKING_ID}/payment`;
const PAYMENT_API = `${API}/bookings/${BOOKING_ID}/payment`;
/** The space in an amount is one that never breaks. */
const PAY = /^Pay EGP\s6,305\.50$/;
const LINK = "https://accept.paymob.com/unifiedcheckout/?clientSecret=1";

function makePayment(overrides: Partial<BookingPayment> = {}): BookingPayment {
  return {
    booking_id: BOOKING_ID,
    booking_status: "awaiting_payment",
    state: "unpaid",
    mode: "live",
    price: "130.00",
    price_currency: "USD",
    amount: "6305.50",
    currency: "EGP",
    rate: "48.50",
    rate_day: "2026-12-22",
    due_at: "2099-12-16T10:00:00Z",
    can_pay: true,
    phone_needed: false,
    waiting: false,
    declined: false,
    paid_at: null,
    refunds: [],
    refund_if_cancelled: null,
    ...overrides,
  };
}

function refund(overrides: Partial<BookingRefund> = {}): BookingRefund {
  return {
    amount: "6305.50",
    reason: "cancelled",
    state: "on_its_way",
    asked_at: "2026-12-22T11:00:00Z",
    returned_at: null,
    ...overrides,
  };
}

const PAID = {
  state: "paid",
  booking_status: "accepted",
  paid_at: "2026-12-22T10:00:00Z",
  can_pay: false,
} as const;

/** A booking to pay, and a payment that a test can change as the payment company would. */
function serve(payment: Partial<BookingPayment> = {}, booking: Partial<Booking> = {}) {
  const state = {
    booking: makeBooking({
      status: "awaiting_payment",
      payment_required: true,
      payment_due_at: "2099-12-16T10:00:00Z",
      ...booking,
    }),
    payment: makePayment(payment),
    sent: [] as unknown[],
    checks: 0,
  };
  server.use(
    http.get(`${API}/bookings/${BOOKING_ID}`, () => HttpResponse.json(state.booking)),
    http.get(PAYMENT_API, () => HttpResponse.json(state.payment)),
    http.post(PAYMENT_API, async ({ request }) => {
      state.sent.push(await request.json());
      return HttpResponse.json({ url: LINK });
    }),
    http.post(`${PAYMENT_API}/check`, () => {
      state.checks += 1;
      return HttpResponse.json(state.payment);
    }),
  );
  return state;
}

beforeEach(() => {
  vi.mocked(leaveTo).mockClear();
  server.use(...signedInAs(makeUser()));
});

describe("Paying for a booking", () => {
  it("shows both amounts and the deadline, and goes to the payment page", async () => {
    const state = serve();
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: PAY }));
    await waitFor(() => expect(leaveTo).toHaveBeenCalledWith(LINK));
    expect(state.sent).toEqual([{ fresh: false }]);
    const main = screen.getByRole("main");
    expect(main).toHaveTextContent(
      `$130 at 1 USD = 48.5 EGP, the rate of ${formatDate("2026-12-22")}.`,
    );
    expect(main).toHaveTextContent(/Pay by .*2099.*, or the booking expires/);
    expect(main).not.toHaveTextContent("Test mode");
    // The button stays off while the browser is leaving.
    expect(screen.getByRole("button", { name: PAY })).toBeDisabled();
    expect(state.checks).toBe(0);
  });

  it("asks for a phone number only when the booking has none", async () => {
    const state = serve({ phone_needed: true, mode: "test" });
    const { user } = renderApp(PATH);
    const pay = await screen.findByRole("button", { name: PAY });
    expect(screen.getByText(/Pay with a test card/)).toBeInTheDocument();
    await user.click(pay);
    expect(await screen.findByText("Enter a phone number.")).toBeInTheDocument();
    expect(state.sent).toEqual([]);
    await user.type(screen.getByLabelText("Phone"), "+201234567890");
    await user.click(pay);
    await waitFor(() => expect(leaveTo).toHaveBeenCalled());
    expect(state.sent).toEqual([{ fresh: false, phone: "+201234567890" }]);
  });

  it("makes a new page when the last one doesn't open", async () => {
    const state = serve({ waiting: true });
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: /Get a new one/ }));
    await waitFor(() => expect(leaveTo).toHaveBeenCalledTimes(1));
    expect(state.sent).toEqual([{ fresh: true }]);
  });

  it("says so when the payment page can't be opened", async () => {
    serve();
    server.use(http.post(PAYMENT_API, () => apiError(409, "PAYMENT_UNAVAILABLE")));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: PAY }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was charged");
    expect(leaveTo).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("button", { name: PAY })).toBeEnabled());
  });

  it("explains a payment that was declined", async () => {
    serve({ declined: true });
    renderApp(`${PATH}?returned=1`);
    expect(await screen.findByRole("alert")).toHaveTextContent("nothing was charged");
    expect(screen.getByRole("button", { name: PAY })).toBeEnabled();
  });

  it.each([
    [{ amount: null, currency: null, rate: null, can_pay: false }, /paused at the moment/],
    [{ due_at: "2020-01-01T00:00:00Z", can_pay: false }, /The time to pay is over/],
  ])("offers no button while paying isn't possible", async (payment, text) => {
    serve(payment);
    renderApp(PATH);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Pay/ })).not.toBeInTheDocument();
  });

  it("tells a payment that came too late apart", async () => {
    serve(
      { ...PAID, booking_status: "expired", refunds: [refund({ reason: "paid_late" })] },
      { status: "expired", expired_reason: "payment_timeout" },
    );
    renderApp(PATH);
    expect(await screen.findByText("Your payment came too late.")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent(
      /all of it goes back\. EGP\s6,305\.50 is on its way back to the card or wallet/,
    );
  });

  it("leads bookings that aren't paid online to their own page", async () => {
    serve({}, { payment_required: false, status: "accepted" });
    const { router } = renderApp(PATH);
    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/account/bookings/${BOOKING_ID}`),
    );
  });
});

describe("Coming back from the payment page", () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => vi.useRealTimers());

  it("asks until the payment is there", async () => {
    const state = serve({ waiting: true });
    renderApp(`${PATH}?returned=1`);
    expect(await screen.findByText("We are checking your payment.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Pay/ })).not.toBeInTheDocument();
    await waitFor(() => expect(state.checks).toBe(1));
    state.payment = makePayment(PAID);
    state.booking = { ...state.booking, status: "accepted" };
    await act(() => vi.advanceTimersByTimeAsync(7_500));
    expect(await screen.findByText("Paid. Your booking is confirmed.")).toBeInTheDocument();
    const asked = state.checks;
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(state.checks).toBe(asked);
  });

  it("stops after a minute, and then needs a new page to pay", async () => {
    const state = serve({ waiting: true });
    renderApp(`${PATH}?returned=1`);
    await screen.findByText("We are checking your payment.");
    for (let i = 0; i < 10; i += 1) await act(() => vi.advanceTimersByTimeAsync(7_000));
    expect(await screen.findByRole("alert")).toHaveTextContent("haven't heard of a payment yet");
    expect(state.checks).toBeLessThanOrEqual(10);
    const asked = state.checks;
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(state.checks).toBe(asked);
    screen.getByRole("button", { name: PAY }).click();
    await waitFor(() => expect(leaveTo).toHaveBeenCalled());
    expect(state.sent).toEqual([{ fresh: true }]);
  });
});

describe("A booking that is paid online", () => {
  it("leads to the payment, and can be cancelled for free until then", async () => {
    serve();
    renderApp(`/account/bookings/${BOOKING_ID}`);
    expect(await screen.findByRole("link", { name: "Pay now" })).toHaveAttribute("href", PATH);
    const main = screen.getByRole("main");
    expect(main).toHaveTextContent("Waiting for your payment");
    expect(main).toHaveTextContent("You can cancel for free until you have paid.");
    expect(screen.getByRole("button", { name: "Cancel booking" })).toBeInTheDocument();
  });

  it("shows what was paid, and how far each refund is", async () => {
    serve(
      {
        ...PAID,
        booking_status: "cancelled",
        refunds: [
          refund({
            amount: "100",
            reason: "paid_twice",
            state: "returned",
            returned_at: "2026-12-22T11:01:00Z",
          }),
          refund({ amount: "200", reason: "admin", state: "returned_otherwise" }),
          refund({ amount: "3152.75" }),
        ],
      },
      {
        status: "cancelled",
        cancelled_by: "traveler",
        penalty_percent: 50,
        penalty_amount: "65.00",
      },
    );
    renderApp(`/account/bookings/${BOOKING_ID}`);
    expect(await screen.findByRole("heading", { name: "Payment" })).toBeInTheDocument();
    const main = screen.getByRole("main");
    await waitFor(() => expect(main).toHaveTextContent(/EGP\s3,152\.75 is on its way back/));
    expect(main).toHaveTextContent(
      /paid twice, so the second payment goes back\. EGP\s100 went back to .* on .*2026/,
    );
    expect(main).toHaveTextContent(/Our team returned EGP\s200 to you/);
    expect(main).toHaveTextContent("It is kept from your payment");
    expect(main).not.toHaveTextContent("Nothing is charged on this website");
  });

  it("says before cancelling what goes back, next to the penalty", async () => {
    const start = "2099-12-20T06:00:00Z";
    const now = { penalty_percent: 50, penalty_amount: "65.00", applies_until: null };
    const state = serve(
      { ...PAID, refund_if_cancelled: { penalty_amount: "65.00", amount: "3152.75" } },
      { status: "accepted", starts_at: start, cancellation_now: now },
    );
    const { user } = renderApp(`/account/bookings/${BOOKING_ID}`);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("$65 (50%)");
    await waitFor(() =>
      expect(dialog).toHaveTextContent(/EGP\s3,152\.75 goes back to the card or wallet/),
    );

    // The penalty went up meanwhile. The old amount must not stand next to the new one.
    state.payment = makePayment({
      ...PAID,
      refund_if_cancelled: { penalty_amount: "130.00", amount: "0.00" },
    });
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, () =>
        apiError(409, "CANCELLATION_PENALTY_CHANGED", {
          penalty_percent: 100,
          penalty_amount: "130.00",
        }),
      ),
    );
    state.booking = {
      ...state.booking,
      cancellation_now: { ...now, penalty_percent: 100, penalty_amount: "130.00" },
    };
    await user.click(within(dialog).getByRole("button", { name: "Cancel booking" }));
    await waitFor(() => expect(dialog).toHaveTextContent("$130 (100%)"));
    await waitFor(() => expect(dialog).toHaveTextContent("Nothing goes back to you."));
    expect(dialog).not.toHaveTextContent("3,152.75");
  });
});
