import { useQuery } from "@tanstack/react-query";

import { Alert } from "@/components/ui/alert";
import { Section } from "@/components/ui/section";
import { formatMoment, formatPrice } from "@/lib/format";

import { type Booking, type BookingPayment, paymentQuery } from "../api";
import { amountText, askAgainSoon, rateText, refundText } from "../payment";
import { Details } from "./Details";

export function TestMode() {
  return (
    <Alert>
      <p>
        <span className="font-semibold">Test mode.</span> No real money moves. Pay with a test card,
        never with a real one.
      </p>
    </Alert>
  );
}

/** What goes back, and how far it is. */
export function Refunds({ payment }: { payment: BookingPayment }) {
  const { refunds = [], currency } = payment;
  if (!refunds.length || !currency) return null;
  return (
    <Alert>
      <ul className="grid gap-2">
        {refunds.map((refund) => (
          <li key={refund.asked_at + refund.reason}>{refundText(refund, currency)}</li>
        ))}
      </ul>
    </Alert>
  );
}

/** What was paid online for a booking. Nothing at all when nobody paid. */
export function PaymentReceipt({ booking }: { booking: Booking }) {
  const { data: payment } = useQuery({
    ...paymentQuery(booking.id),
    refetchInterval: ({ state }) =>
      askAgainSoon(
        (state.data?.refunds ?? []).filter((r) => r.state === "on_its_way").map((r) => r.asked_at),
      ),
  });
  if (payment?.state !== "paid") return null;
  return (
    <Section title="Payment">
      <div className="grid gap-4">
        {payment.mode === "test" ? <TestMode /> : null}
        <Refunds payment={payment} />
        <Details
          rows={[
            ["Paid", amountText(payment)],
            ["Price", formatPrice(payment.price, payment.price_currency)],
            ["Exchange rate", rateText(payment)],
            ["Paid on", payment.paid_at ? formatMoment(payment.paid_at) : null],
          ]}
        />
      </div>
    </Section>
  );
}
