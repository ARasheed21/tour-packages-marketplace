import { useQuery } from "@tanstack/react-query";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Section } from "@/components/ui/section";
import { Details } from "@/features/bookings/components/Details";
import { formatMoment, formatPrice } from "@/lib/format";

import { type AdminPayment, bookingPaymentQuery } from "../api";

const ATTENTION: Record<NonNullable<AdminPayment["needs_attention"]>, string> = {
  paid_late: "The money arrived after this booking had closed, so it has to go back.",
  paid_twice: "This booking was paid more than once, so one payment has to go back.",
};

const ATTEMPT: Record<string, string> = {
  creating: "Page being made",
  open: "Page open",
  paid: "Paid",
  failed: "Declined",
  closed: "Given up",
};

/** The payment of an online booking, with the numbers that find it in the payment dashboard. */
export function BookingPayment({ bookingId }: { bookingId: string }) {
  const { data: payment, error } = useQuery({ ...bookingPaymentQuery(bookingId), retry: false });
  const none = error instanceof ApiError && error.status === 404;
  return (
    <Section title="Online payment">
      {payment ? (
        <Payment payment={payment} />
      ) : (
        <p className="text-sm text-muted-foreground">
          {none
            ? "Nobody has tried to pay yet."
            : error
              ? "The payment didn't load. Reload the page to try again."
              : "Loading the payment…"}
        </p>
      )}
    </Section>
  );
}

function Payment({ payment }: { payment: AdminPayment }) {
  const { needs_attention: attention, rate, price_currency: base, currency } = payment;
  return (
    <div className="grid gap-4">
      {attention ? (
        <Alert tone="danger">
          <p>
            {ATTENTION[attention]} Refund it in the payment company&apos;s dashboard, with the
            transaction number below.
          </p>
        </Alert>
      ) : null}
      <Details
        rows={[
          ["State", payment.state === "paid" ? "Paid" : "Not paid yet"],
          ["Mode", payment.mode === "test" ? "Test, no real money" : "Live"],
          ["Amount", formatPrice(payment.amount, currency)],
          ["Price", formatPrice(payment.price, base)],
          ["Exchange rate", `1 ${base} = ${Number(rate)} ${currency}, ${payment.rate_day}`],
          ["Commission", `${payment.commission_percent}%`],
          ["Paid on", payment.paid_at ? formatMoment(payment.paid_at) : null],
        ]}
      />
      <div>
        <h3 className="text-sm font-semibold">Tries, newest first</h3>
        <ul className="mt-1 divide-y divide-border text-sm">
          {payment.attempts.map((attempt) => (
            <li key={attempt.id} className="py-2 wrap-anywhere">
              {formatMoment(attempt.created_at)}: {ATTEMPT[attempt.status] ?? attempt.status}
              {attempt.gateway_order_id ? `. Order ${attempt.gateway_order_id}` : ""}
              {attempt.gateway_transaction_id
                ? `, transaction ${attempt.gateway_transaction_id}`
                : ""}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
