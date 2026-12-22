import type { components } from "@/api/schema";
import { Section } from "@/components/ui/section";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";

type Schemas = components["schemas"];
type AnyBooking =
  Schemas["BookingOut"] | Schemas["ProviderBookingOut"] | Schemas["AdminBookingOut"];

/** The terms a booking was made with, the same for the traveler, the provider and our team. */
export function BookingCancellation({ booking }: { booking: AnyBooking }) {
  const { status, cancellation_terms: terms } = booking;
  if (
    !terms ||
    !["pending", "awaiting_payment", "accepted", "cancelled", "no_show"].includes(status)
  )
    return null;
  const note = booking.free_cancellation
    ? "Our team moved the start of this tour, so cancelling is free until it starts."
    : status === "pending"
      ? "Cancelling is free while the request is waiting. This counts once it is accepted:"
      : status === "awaiting_payment"
        ? "Cancelling is free until it is paid. This counts after that:"
        : null;
  return (
    <Section title="Cancellation policy">
      {note ? <p className="mb-3 max-w-prose font-medium">{note}</p> : null}
      <CancellationTerms
        terms={terms}
        departure={{ startsAt: booking.starts_at, timeZone: booking.time_zone }}
        price={{ total: booking.total_price, currency: booking.currency }}
      />
    </Section>
  );
}
