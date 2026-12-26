import type { Columns } from "@/components/ui/list-panel";
import { BookingLine } from "@/features/bookings/components/BookingLine";

import { formatTimeLeft } from "@/lib/format";

import type { ProviderBooking } from "../api";
import { providerBookingPath } from "../paths";
import { useCanSell } from "../use-profile";
import { answerBy, canComplete, providerStatusLabel } from "./status";

/** One booking as the provider sees it, with what to do next. */
export function ProviderBookingRow({
  booking,
  columns,
  heading,
}: {
  booking: ProviderBooking;
  columns?: Columns;
  heading?: "h2" | "h3";
}) {
  const canSell = useCanSell();
  const now = new Date();
  const over = canComplete(booking, now);
  const next = over ? "Mark as completed" : answerBy(booking, now);
  const left = booking.answer_due_at && formatTimeLeft(booking.answer_due_at, now);
  // On the dashboard the title of the group says what the state is.
  const ask = columns === undefined && canSell && next !== null;
  return (
    <BookingLine
      booking={booking}
      columns={columns}
      heading={heading}
      to={providerBookingPath(booking.id)}
      traveler={booking.contact_name}
      statusLabel={ask ? null : providerStatusLabel(booking)}
      next={
        ask ? (
          <>
            {over || !left ? null : <span className="font-semibold text-primary">{left}</span>}
            {/* Looks like a button for the eye. The link of the title covers the whole row. */}
            <span className="rounded-control bg-primary px-3 py-1.5 font-semibold text-primary-foreground">
              {over ? "Mark as completed" : "Answer"}
            </span>
          </>
        ) : next && canSell ? (
          <span className="font-semibold text-primary">{next}</span>
        ) : null
      }
    />
  );
}
