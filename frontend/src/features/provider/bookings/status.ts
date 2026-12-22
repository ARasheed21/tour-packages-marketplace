import type { BookingStatus } from "@/features/bookings/api";
import { STATUS_LABEL } from "@/features/bookings/status";
import { formatMoment } from "@/lib/format";

import type { ProviderBooking } from "../api";

/** The same words as travelers see, apart from who has to answer. */
export const PROVIDER_STATUS_LABEL: Record<BookingStatus, string> = {
  ...STATUS_LABEL,
  pending: "Waiting for your answer",
  no_show: "No-show",
  expired: "Expired: no answer",
};

/** Today's calendar day in UTC, for filters on tour dates. */
export function utcToday(now: Date): string {
  return now.toISOString().slice(0, 10);
}

type Trip = Pick<ProviderBooking, "status" | "starts_at" | "answer_due_at"> &
  Partial<Pick<ProviderBooking, "expired_reason" | "completion_held" | "auto_complete_at">>;

/**
 * The API completes a booking, or marks a no-show, once the tour has started on the tour's own
 * clock. A booking the traveler reported a problem with waits for our team.
 */
export function canComplete(
  booking: Pick<Trip, "status" | "starts_at" | "completion_held">,
  now: Date,
): boolean {
  return (
    booking.status === "accepted" && !booking.completion_held && new Date(booking.starts_at) <= now
  );
}

/** An accepted booking, until the tour starts. A waiting request is declined instead. */
export function canCancelTrip(booking: Pick<Trip, "status" | "starts_at">, now: Date): boolean {
  return booking.status === "accepted" && now < new Date(booking.starts_at);
}

/** A no-show can be marked while a problem report waits, too: our team decides then. */
export function canMarkNoShow(booking: Pick<Trip, "status" | "starts_at">, now: Date): boolean {
  return booking.status === "accepted" && new Date(booking.starts_at) <= now;
}

/** The API takes no late yes. A no is fine until the request closes by itself. */
export function canAccept(booking: Trip, now: Date): boolean {
  const due = booking.answer_due_at;
  return booking.status === "pending" && (!due || now < new Date(due));
}

/** "Answer by …", while there is still time. */
export function answerBy(booking: Trip, now: Date): string | null {
  const due = booking.answer_due_at;
  return due && now < new Date(due) ? `Answer by ${formatMoment(due)}` : null;
}

/** What the status means for the provider, and what comes next. */
export function providerStatusText(booking: Trip, now: Date): string {
  switch (booking.status) {
    case "pending": {
      const due = booking.answer_due_at;
      if (!due) return "The places are held until you answer.";
      return now < new Date(due)
        ? `The places are held until ${formatMoment(due)}. Without an answer, the request then expires by itself.`
        : "The time to answer is over, so this request can't be accepted any more. Decline it, or let it expire by itself.";
    }
    case "accepted":
      if (booking.completion_held)
        return "The traveler reported a problem, so this booking doesn't complete until our team has looked at it. We may contact you.";
      if (!canComplete(booking, now))
        return "The traveler is coming. You can mark the booking as completed, or as a no-show, once the tour has started.";
      return booking.auto_complete_at
        ? `Did the trip take place? Mark it as completed. If the traveler didn't come, mark a no-show. Otherwise it completes by itself on or soon after ${formatMoment(booking.auto_complete_at)}.`
        : "Did the trip take place? Mark it as completed, or mark a no-show if the traveler didn't come.";
    case "no_show":
      return booking.completion_held
        ? "The traveler reported a problem with this no-show. Our team will look at it and may contact you."
        : "The traveler didn't come. They can report a problem for 14 days if they disagree.";
    case "completed":
      return "The trip took place. The traveler can write a review.";
    case "rejected":
      return "The places are free again for other travelers.";
    case "expired":
      return booking.expired_reason === "date_passed"
        ? "The tour started before you answered, so the request expired. The places are free again."
        : "You didn't answer in time, so the request expired. The places are free again. Answer requests soon, so travelers can count on you.";
    case "cancelled":
      return "The places are free again for other travelers.";
  }
}
