import { useQuery } from "@tanstack/react-query";

import { Alert } from "@/components/ui/alert";
import { Section } from "@/components/ui/section";
import { formatMoment, formatPrice } from "@/lib/format";

import { type Booking, paymentQuery } from "../api";
import { amountText, attentionText, rateText } from "../payment";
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

/** What was paid online for a booking. Nothing at all when nobody paid. */
export function PaymentReceipt({ booking }: { booking: Booking }) {
  const { data: payment } = useQuery(paymentQuery(booking.id));
  if (payment?.state !== "paid") return null;
  const attention = attentionText(payment);
  const returned =
    booking.status === "cancelled" && booking.penalty_percent !== 100 && !attention
      ? "Our team returns the money to you, minus the penalty if there is one."
      : null;
  return (
    <Section title="Payment">
      <div className="grid gap-4">
        {payment.mode === "test" ? <TestMode /> : null}
        {(attention ?? returned) ? (
          <Alert>
            <p>{attention ?? returned}</p>
          </Alert>
        ) : null}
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
