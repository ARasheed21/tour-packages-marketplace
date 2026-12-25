import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { bookPath } from "@/features/bookings/paths";
import { formatMonth, formatPrice, formatSoonDate } from "@/lib/format";

import type { Tour } from "../api";
import { priceOf } from "../price";
import type { DateChoice } from "../use-chosen-date";
import { focusDates } from "./focus-dates";

/**
 * Below the desktop width: the chosen date, its price and the button, always within reach. Without
 * a date, because the chosen one is gone or the month has none, it leads to the others.
 */
export function BookingBar({
  tour,
  choice: { chosen: date, missing, shown },
}: {
  tour: Tour;
  choice: DateChoice;
}) {
  const fullMonth = missing === "month" && shown ? formatMonth(shown.month) : null;
  return (
    <section
      aria-label="Your choice"
      className="sticky bottom-0 z-30 flex items-center justify-between gap-3.5 border-t border-border-strong bg-surface px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-8px_24px_rgb(0_30_60/0.14)] sm:px-6 lg:hidden print:hidden"
    >
      {date ? (
        <>
          <p className="min-w-0 text-caption text-muted-foreground">
            <span className="text-xl leading-tight font-bold text-accent-text">
              {formatPrice(priceOf(tour, date), tour.currency)}
            </span>{" "}
            per person <span className="block text-sm">{formatSoonDate(date.date)}</span>
          </p>
          <Button asChild size="lg" className="px-5">
            <Link to={bookPath(tour, date.id)}>Request to book</Link>
          </Button>
        </>
      ) : (
        <>
          <p className="min-w-0 text-sm font-medium">
            {fullMonth ? `No places in ${fullMonth}.` : "Your date can't be booked any more."}
          </p>
          <Button size="lg" className="px-5" onClick={focusDates}>
            {fullMonth ? "Choose a month" : "Choose a date"}
          </Button>
        </>
      )}
    </section>
  );
}
