import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { bookPath } from "@/features/bookings/paths";
import { formatPrice, formatSoonDate } from "@/lib/format";

import type { Tour, TourDate } from "../api";
import { priceOf } from "../price";

/** Below the desktop width: the chosen date, its price and the button, always within reach. */
export function BookingBar({ tour, date }: { tour: Tour; date: TourDate }) {
  return (
    <section
      aria-label="Your choice"
      className="sticky bottom-0 z-30 flex items-center justify-between gap-3.5 border-t border-border-strong bg-surface px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-8px_24px_rgb(0_30_60/0.14)] sm:px-6 lg:hidden print:hidden"
    >
      <p className="min-w-0 text-caption text-muted-foreground">
        <span className="text-xl leading-tight font-bold text-accent-text">
          {formatPrice(priceOf(tour, date), tour.currency)}
        </span>{" "}
        per person <span className="block text-sm">{formatSoonDate(date.date)}</span>
      </p>
      <Button asChild size="lg" className="px-5">
        <Link to={bookPath(tour, date.id)}>Request to book</Link>
      </Button>
    </section>
  );
}
