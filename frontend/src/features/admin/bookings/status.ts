import type { BookingStatus } from "@/features/bookings/api";
import { STATUS_LABEL } from "@/features/bookings/status";
import { formatMoment } from "@/lib/format";

import type { AdminBooking } from "../api";

/** The traveler's words, apart from what reads better for the platform's team. */
export const ADMIN_STATUS_LABEL: Record<BookingStatus, string> = {
  ...STATUS_LABEL,
  awaiting_payment: "Waiting for the payment",
  expired: "Expired",
  no_show: "No-show",
};

type Closing = Pick<AdminBooking, "status" | "starts_at">;

function started(booking: Closing, now: Date): boolean {
  return new Date(booking.starts_at) <= now;
}

/** Admins may also complete a held booking, or turn a no-show into completed. */
export function adminCanComplete(booking: Closing, now: Date): boolean {
  return (booking.status === "accepted" && started(booking, now)) || booking.status === "no_show";
}

/** Or turn a completed booking into a no-show: the API refuses it once there is a review. */
export function adminCanMarkNoShow(booking: Closing, now: Date): boolean {
  if (booking.status === "completed") return true;
  return booking.status === "accepted" && started(booking, now);
}

/** What the status means for an admin. */
export function adminBookingText(
  booking: Pick<
    AdminBooking,
    | "status"
    | "starts_at"
    | "completion_held"
    | "auto_complete_at"
    | "expired_reason"
    | "payment_due_at"
  >,
  now: Date,
): string {
  if (booking.completion_held && booking.status === "completed")
    return "The traveler reported a problem after the trip. Its money isn't paid out until you decide. Read their note, refund a part if it is right, then release the hold, or mark a no-show.";
  if (booking.completion_held)
    return "The traveler reported a problem, so this doesn't complete by itself. Read their note, then complete it, mark a no-show, cancel it or release the hold.";
  switch (booking.status) {
    case "pending":
      return "The provider has to answer. The places are held until then.";
    case "awaiting_payment":
      return `The provider accepted. The traveler has to pay online${booking.payment_due_at ? ` by ${formatMoment(booking.payment_due_at)}` : ""}, or the booking expires. The places are held until then.`;
    case "accepted":
      if (!started(booking, now))
        return "The trip is planned. If one side can't make it any more, you can cancel it for them.";
      return booking.auto_complete_at
        ? `The trip has started. It completes by itself on or soon after ${formatMoment(booking.auto_complete_at)}, unless someone marks it first.`
        : "The trip has started. Mark it as completed or as a no-show.";
    case "no_show":
      return "The provider says the traveler didn't come. The traveler can report a problem for 14 days. If it was a mistake, mark it as completed.";
    case "completed":
      return "The trip took place. The traveler can write a review.";
    case "rejected":
      return "The request was declined. The places are free again.";
    case "expired":
      return booking.expired_reason === "payment_timeout"
        ? "The traveler didn't pay in time, so the booking expired. The places are free again."
        : "Nobody answered in time, so the request expired. The places are free again.";
    case "cancelled":
      return "The places are free again for other travelers.";
  }
}
