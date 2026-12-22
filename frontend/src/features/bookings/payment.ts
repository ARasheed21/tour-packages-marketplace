import { formatPrice } from "@/lib/format";

import type { BookingPayment } from "./api";

/** Money that came but wasn't needed. Null when everything is as it should be. */
export function attentionText({ attention }: BookingPayment): string | null {
  if (attention === "paid_late")
    return "Your payment arrived when this booking was already closed. Our team returns the money to you.";
  if (attention === "paid_twice")
    return "This booking was paid more than once. Our team returns what you paid too much.";
  return null;
}

export function amountText({ amount, currency }: BookingPayment): string | null {
  return amount && currency ? formatPrice(amount, currency) : null;
}

export function rateText(payment: BookingPayment): string | null {
  return payment.rate && payment.currency
    ? `1 ${payment.price_currency} = ${Number(payment.rate)} ${payment.currency}`
    : null;
}
