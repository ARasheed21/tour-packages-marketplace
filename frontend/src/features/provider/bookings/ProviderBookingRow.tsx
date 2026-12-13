import { BookingRow } from "@/features/bookings/components/BookingCard";

import type { ProviderBooking } from "../api";
import { providerBookingPath } from "../paths";
import { useCanSell } from "../use-profile";
import { answerBy, canComplete, PROVIDER_STATUS_LABEL } from "./status";

/** One booking as the provider sees it, with what to do next. */
export function ProviderBookingRow({ booking }: { booking: ProviderBooking }) {
  const canSell = useCanSell();
  const now = new Date();
  const next = canComplete(booking, now) ? "Mark as completed" : answerBy(booking, now);
  return (
    <BookingRow
      booking={booking}
      to={providerBookingPath(booking.id)}
      who={booking.contact_name}
      statusLabel={PROVIDER_STATUS_LABEL[booking.status]}
    >
      {next && canSell ? <span className="text-sm font-semibold text-primary">{next}</span> : null}
    </BookingRow>
  );
}
