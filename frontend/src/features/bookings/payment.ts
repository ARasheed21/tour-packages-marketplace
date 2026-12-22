import { formatMoment, formatPrice } from "@/lib/format";

import type { BookingPayment, BookingRefund } from "./api";

/** Why money goes back. A cancelled booking says it itself. */
const WHY: Record<BookingRefund["reason"], string | null> = {
  cancelled: null,
  paid_late: "Your payment arrived when this booking was already closed, so all of it goes back.",
  paid_twice: "This booking was paid twice, so the second payment goes back.",
  admin: "Our team gives you money back for this booking.",
};

/** What goes back, why, and how far it is. */
export function refundText(refund: BookingRefund, currency: string): string {
  const amount = formatPrice(refund.amount, currency);
  const where = "to the card or wallet you paid with";
  const how = {
    on_its_way: `${amount} is on its way back ${where}. You get an email once it is sent.`,
    returned: `${amount} went back ${where}${refund.returned_at ? ` on ${formatMoment(refund.returned_at)}` : ""}. Your bank decides when you see it.`,
    returned_otherwise: `Our team returned ${amount} to you.`,
  }[refund.state];
  return [WHY[refund.reason], how].filter(Boolean).join(" ");
}

/** What goes back when it is cancelled now. Null unless it belongs to the penalty shown. */
export function refundIfCancelled(
  payment: BookingPayment | undefined,
  penalty: string,
): string | null {
  const refund = payment?.refund_if_cancelled;
  if (!refund || !payment.currency || Number(refund.penalty_amount) !== Number(penalty))
    return null;
  return Number(refund.amount) === 0
    ? "Nothing goes back to you."
    : `${formatPrice(refund.amount, payment.currency)} goes back to the card or wallet you paid with.`;
}

/** Refunds are usually sent within seconds, so a page that shows a new one looks again. */
export function askAgainSoon(asked: readonly string[]): number | false {
  return asked.some((at) => Date.now() - Date.parse(at) < 60_000) ? 5_000 : false;
}

export function amountText({ amount, currency }: BookingPayment): string | null {
  return amount && currency ? formatPrice(amount, currency) : null;
}

export function rateText(payment: BookingPayment): string | null {
  return payment.rate && payment.currency
    ? `1 ${payment.price_currency} = ${Number(payment.rate)} ${payment.currency}`
    : null;
}
