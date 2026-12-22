import type { ReactNode } from "react";
import { Link } from "react-router";

import { formatMoment, formatPrice, formatStartTime, formatTravelers } from "@/lib/format";

import type { Booking } from "../api";
import { bookingPath } from "../paths";
import { statusLabel } from "../status";
import { DateLeaf } from "./DateLeaf";
import { StatusBadge } from "./StatusBadge";

type Shown = Pick<
  Booking,
  | "status"
  | "date"
  | "starts_at"
  | "time_zone"
  | "tour"
  | "number_of_travelers"
  | "total_price"
  | "currency"
>;

/** One booking in a list. The title's link covers the whole card. */
export function BookingRow({
  booking,
  to,
  who,
  statusLabel,
  children,
}: {
  booking: Shown;
  to: string;
  /** The other side: the provider for a traveler, and the traveler for a provider. */
  who: string;
  statusLabel?: string;
  /** What comes next, under the status. */
  children?: ReactNode;
}) {
  const over = booking.status === "cancelled" || booking.status === "rejected";
  return (
    <article className="relative flex gap-4 rounded-card border border-border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:items-center sm:p-5">
      <DateLeaf date={booking.date} faded={over} />
      <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 className="line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
            <Link
              to={to}
              className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
            >
              {booking.tour.title}
            </Link>
          </h2>
          <p className="mt-0.5 truncate text-sm text-muted-foreground">{who}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Starts {formatStartTime(booking.starts_at, booking.time_zone)}
          </p>
          <p className="mt-1 text-sm">
            {formatTravelers(booking.number_of_travelers)},{" "}
            <span className="font-semibold text-accent-text">
              {formatPrice(booking.total_price, booking.currency)}
            </span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2 sm:flex-col sm:items-end">
          <StatusBadge status={booking.status} label={statusLabel} />
          {children}
        </div>
      </div>
    </article>
  );
}

export function BookingCard({ booking }: { booking: Booking }) {
  return (
    <BookingRow
      booking={booking}
      to={bookingPath(booking.id)}
      who={booking.provider.business_name}
      statusLabel={statusLabel(booking)}
    >
      {booking.status === "awaiting_payment" && booking.payment_due_at ? (
        <span className="text-sm font-semibold text-primary">
          Pay by {formatMoment(booking.payment_due_at)}
        </span>
      ) : null}
      {booking.status === "completed" && !booking.review ? (
        <span className="text-sm font-semibold text-primary">Write a review</span>
      ) : null}
    </BookingRow>
  );
}
