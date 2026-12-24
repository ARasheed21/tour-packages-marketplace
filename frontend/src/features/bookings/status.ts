import { penaltyText, recordedPenalty } from "@/features/cancellation/terms";
import { formatMoment, formatTourStart } from "@/lib/format";

import type { Booking, BookingStatus } from "./api";

export const STATUSES: readonly BookingStatus[] = [
  "pending",
  "awaiting_payment",
  "accepted",
  "completed",
  "no_show",
  "rejected",
  "expired",
  "cancelled",
];

export const STATUS_LABEL: Record<BookingStatus, string> = {
  pending: "Waiting for an answer",
  awaiting_payment: "Waiting for your payment",
  accepted: "Accepted",
  completed: "Completed",
  no_show: "No-show",
  rejected: "Not accepted",
  expired: "Expired",
  cancelled: "Cancelled",
};

/** The same, and why a booking expired. */
export function statusLabel(booking: Pick<Booking, "status" | "expired_reason">): string {
  if (booking.status !== "expired") return STATUS_LABEL[booking.status];
  return booking.expired_reason === "payment_timeout" ? "Not paid in time" : "No answer in time";
}

export function readStatus(value: string | null): BookingStatus | null {
  return STATUSES.find((status) => status === value) ?? null;
}

type Limits = Pick<
  Booking,
  "status" | "starts_at" | "time_zone" | "currency" | "cancellation_now" | "payment_required"
>;

/** The API decides in the end. This only avoids offering what it would refuse. */
export function canCancel(booking: Limits, now: Date): boolean {
  if (booking.status === "pending" || booking.status === "awaiting_payment") return true;
  if (booking.status !== "accepted") return false;
  return Boolean(booking.cancellation_now) && now < new Date(booking.starts_at);
}

/** What cancelling costs now and until when, in words. Null when it isn't possible. */
export function cancelRule(booking: Limits, now: Date): string | null {
  if (!canCancel(booking, now)) return null;
  if (booking.status === "pending") return "You can cancel for free while the request is waiting.";
  if (booking.status === "awaiting_payment") return "You can cancel for free until you have paid.";
  const cost = booking.cancellation_now;
  if (!cost) return null;
  const until = cost.applies_until && formatTourStart(cost.applies_until, booking.time_zone);
  if (cost.penalty_percent === 0)
    return `You can cancel for free until ${until ?? "the tour starts"}.`;
  const later = until ? ` It goes up after ${until}.` : "";
  return `You can cancel until the tour starts. ${penaltyText(cost, booking.currency, booking.payment_required)}${later}`;
}

/** Who ended it and what is due. Bookings from before there were policies don't say. */
function cancelledText(booking: Booking): string {
  const provider = booking.provider.business_name;
  const who = {
    traveler: "You cancelled this booking.",
    provider: `${provider} cancelled this booking.`,
    admin: "Our team cancelled this booking.",
    system: "This booking was cancelled automatically.",
  };
  return [
    booking.cancelled_by ? who[booking.cancelled_by] : null,
    "Your places were released.",
    dueText(booking),
  ]
    .filter(Boolean)
    .join(" ");
}

function dueText(booking: Booking): string | null {
  const penalty = recordedPenalty(booking);
  if (!penalty) return null;
  return penalty.penalty_percent === 0
    ? "There is no penalty."
    : penaltyText(penalty, booking.currency, booking.payment_required);
}

/** What the status means for the traveler, and what comes next. */
export function statusText(booking: Booking, now: Date): string {
  const provider = booking.provider.business_name;
  switch (booking.status) {
    case "pending":
      return booking.answer_due_at
        ? `${provider} has until ${formatMoment(booking.answer_due_at)} to answer. Your places are held until then.`
        : `${provider} has your request. Your places are held until they answer.`;
    case "awaiting_payment": {
      const due = booking.payment_due_at;
      return due && now >= new Date(due)
        ? "The time to pay is over. If you have paid, your booking is confirmed soon. If not, it expires and your places are released."
        : `${provider} accepted your request. Pay online${due ? ` by ${formatMoment(due)}` : ""} to confirm it. Without a payment, it expires and your places are released.`;
    }
    case "accepted":
      if (booking.completion_held)
        return "You reported a problem. Our team is looking at it and will contact you.";
      if (new Date(booking.starts_at) > now)
        return `${provider} is expecting you. They have your contact details.`;
      return booking.auto_complete_at
        ? `You can review this tour once it is completed: ${provider} marks it, or it completes by itself on or soon after ${formatMoment(booking.auto_complete_at)}. If something went wrong, report a problem, at the latest 14 days after it completes.`
        : `You can review this tour once ${provider} marks it as completed.`;
    case "completed":
      if (booking.completion_held)
        return "You reported a problem. Our team is looking at it and will contact you.";
      return booking.review
        ? "Thank you for your review."
        : "How was it? Your review helps other travelers choose.";
    case "no_show": {
      const missed = dueText(booking);
      return booking.completion_held
        ? "You reported a problem. Our team is looking at it and will contact you."
        : `${provider} says you didn't come to this tour. If you were there, or something went wrong, report a problem within 14 days.${missed ? ` ${missed}` : ""}`;
    }
    case "rejected":
      return "Your places were released. You can ask for another date or look for a similar tour.";
    case "expired":
      if (booking.expired_reason === "payment_timeout")
        return "It wasn't paid in time, so the booking expired. Your places were released. You can ask for another date or look for a similar tour.";
      return booking.expired_reason === "date_passed"
        ? `The tour started before ${provider} answered, so the request expired. Your places were released.`
        : `${provider} didn't answer in time, so the request expired. Your places were released. You can ask for another date or look for a similar tour.`;
    case "cancelled":
      return cancelledText(booking);
  }
}

/** A problem can be reported for this long after a booking was closed, as the API allows. */
const REPORT_DAYS = 14;

/** Whether the traveler can still report a problem. The API decides in the end. */
export function canReportProblem(
  booking: Pick<
    Booking,
    | "status"
    | "starts_at"
    | "auto_complete_at"
    | "completed_at"
    | "completed_by"
    | "completion_held"
  >,
  now: Date,
): boolean {
  if (booking.completion_held) return false;
  if (booking.status === "accepted") {
    const until = booking.auto_complete_at;
    return new Date(booking.starts_at) <= now && (!until || now < new Date(until));
  }
  // What our team completed, it has looked at.
  const closed =
    booking.status === "no_show" ||
    (booking.status === "completed" && booking.completed_by !== "admin");
  if (closed && booking.completed_at) {
    const until = new Date(booking.completed_at).getTime() + REPORT_DAYS * 86_400_000;
    return now.getTime() < until;
  }
  return false;
}
