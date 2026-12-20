import type { BookingStatus } from "@/features/bookings/api";
import { STATUS_LABEL } from "@/features/bookings/status";
import { canComplete } from "@/features/provider/bookings/status";

import type { AdminBooking } from "../api";

/** The traveler's words, apart from what reads better for the platform's team. */
export const ADMIN_STATUS_LABEL: Record<BookingStatus, string> = {
  ...STATUS_LABEL,
  expired: "Expired",
};

/** What the status means for an admin. */
export function adminBookingText(
  booking: Pick<AdminBooking, "status" | "starts_at">,
  now: Date,
): string {
  switch (booking.status) {
    case "pending":
      return "The provider has to answer. The places are held until then.";
    case "accepted":
      return canComplete(booking, now)
        ? "Did the trip take place? Then mark it as completed, so the traveler can write a review."
        : "The trip is planned. If one side can't make it any more, you can cancel it for them.";
    case "completed":
      return "The trip took place. The traveler can write a review.";
    case "rejected":
      return "The request was declined. The places are free again.";
    case "expired":
      return "Nobody answered in time, so the request expired. The places are free again.";
    case "cancelled":
      return "The places are free again for other travelers.";
  }
}
