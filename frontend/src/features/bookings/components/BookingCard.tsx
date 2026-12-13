import { Link } from "react-router";

import { formatPrice, formatTravelers } from "@/lib/format";

import type { Booking } from "../api";
import { bookingPath } from "../paths";
import { DateLeaf } from "./DateLeaf";
import { StatusBadge } from "./StatusBadge";

/** One booking in the list. The title's link covers the whole card. */
export function BookingCard({ booking }: { booking: Booking }) {
  const over = booking.status === "cancelled" || booking.status === "rejected";
  return (
    <article className="relative flex gap-4 rounded-card border border-border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:items-center sm:p-5">
      <DateLeaf date={booking.date} faded={over} />
      <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 className="line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
            <Link
              to={bookingPath(booking.id)}
              className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
            >
              {booking.tour.title}
            </Link>
          </h2>
          <p className="mt-0.5 truncate text-sm text-muted-foreground">
            {booking.provider.business_name}
          </p>
          <p className="mt-1 text-sm">
            {formatTravelers(booking.number_of_travelers)},{" "}
            <span className="font-semibold text-accent-text">
              {formatPrice(booking.total_price, booking.currency)}
            </span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2 sm:flex-col sm:items-end">
          <StatusBadge status={booking.status} />
          {booking.status === "completed" && !booking.review ? (
            <span className="text-sm font-semibold text-primary">Write a review</span>
          ) : null}
        </div>
      </div>
    </article>
  );
}
