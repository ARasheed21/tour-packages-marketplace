import { formatMoment } from "@/lib/format";

import type { Booking, BookingStatus } from "./api";

export const STATUSES: readonly BookingStatus[] = [
  "pending",
  "accepted",
  "completed",
  "no_show",
  "rejected",
  "expired",
  "cancelled",
];

export const STATUS_LABEL: Record<BookingStatus, string> = {
  pending: "Waiting for an answer",
  accepted: "Accepted",
  completed: "Completed",
  no_show: "No-show",
  rejected: "Not accepted",
  expired: "No answer in time",
  cancelled: "Cancelled",
};

export function readStatus(value: string | null): BookingStatus | null {
  return STATUSES.find((status) => status === value) ?? null;
}

type Limits = Pick<Booking, "status" | "cancellation_deadline" | "provider">;

/** The API decides in the end. This only avoids offering what it would refuse. */
export function canCancel(booking: Limits, now: Date): boolean {
  if (booking.status === "pending") return true;
  if (booking.status !== "accepted") return false;
  const deadline = booking.cancellation_deadline;
  return deadline == null || now <= new Date(deadline);
}

/** What accepting means for cancelling. Dates that are close can have their deadline behind them. */
export function cancelOnceAccepted(deadline: string, now: Date): string {
  return now <= new Date(deadline)
    ? `Once it is accepted, you can cancel until ${formatMoment(deadline)}.`
    : "Once it is accepted, you can't cancel it any more, because the date is so close.";
}

/** Until when this booking can be cancelled, in words. Null when it is over. */
export function cancelRule(booking: Limits, now: Date): string | null {
  const deadline = booking.cancellation_deadline;
  const open = deadline != null && now <= new Date(deadline);
  if (booking.status === "pending") {
    const later = deadline ? ` ${cancelOnceAccepted(deadline, now)}` : "";
    return `You can cancel at any time while the request is waiting.${later}`;
  }
  if (booking.status !== "accepted" || deadline == null) return null;
  // The platform decides whether travelers see the contact details, so there may be none.
  const reachable = booking.provider.contact_email ?? booking.provider.phone;
  const advice = reachable ? " Contact the provider if your plans changed." : "";
  return open
    ? `You can cancel until ${formatMoment(deadline)}.`
    : `The time to cancel ended on ${formatMoment(deadline)}.${advice}`;
}

/** What the status means for the traveler, and what comes next. */
export function statusText(booking: Booking, now: Date): string {
  const provider = booking.provider.business_name;
  switch (booking.status) {
    case "pending":
      return booking.answer_due_at
        ? `${provider} has until ${formatMoment(booking.answer_due_at)} to answer. Your places are held until then.`
        : `${provider} has your request. Your places are held until they answer.`;
    case "accepted":
      if (booking.completion_held)
        return "You reported a problem. Our team is looking at it and will contact you.";
      if (new Date(booking.starts_at) > now)
        return `${provider} is expecting you. They have your contact details.`;
      return booking.auto_complete_at
        ? `You can review this tour once it is completed: ${provider} marks it, or it completes by itself on or soon after ${formatMoment(booking.auto_complete_at)}. If something went wrong, report a problem before then.`
        : `You can review this tour once ${provider} marks it as completed.`;
    case "completed":
      return booking.review
        ? "Thank you for your review."
        : "How was it? Your review helps other travelers choose.";
    case "no_show":
      return booking.completion_held
        ? "You reported a problem. Our team is looking at it and will contact you."
        : `${provider} says you didn't come to this tour. If you were there, or something went wrong, report a problem within 14 days.`;
    case "rejected":
      return "Your places were released. You can ask for another date or look for a similar tour.";
    case "expired":
      return booking.expired_reason === "date_passed"
        ? `The tour started before ${provider} answered, so the request expired. Your places were released.`
        : `${provider} didn't answer in time, so the request expired. Your places were released. You can ask for another date or look for a similar tour.`;
    case "cancelled":
      return "Your places were released.";
  }
}

/** A no-show can be disputed for this long after it was marked, as the API allows. */
const NO_SHOW_REPORT_DAYS = 14;

/** Whether the traveler can still report a problem. The API decides in the end. */
export function canReportProblem(
  booking: Pick<
    Booking,
    "status" | "starts_at" | "auto_complete_at" | "completed_at" | "completion_held"
  >,
  now: Date,
): boolean {
  if (booking.completion_held) return false;
  if (booking.status === "accepted") {
    const until = booking.auto_complete_at;
    return new Date(booking.starts_at) <= now && (!until || now < new Date(until));
  }
  if (booking.status === "no_show" && booking.completed_at) {
    const until = new Date(booking.completed_at).getTime() + NO_SHOW_REPORT_DAYS * 86_400_000;
    return now.getTime() < until;
  }
  return false;
}
