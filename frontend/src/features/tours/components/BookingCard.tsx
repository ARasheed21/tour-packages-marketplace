import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { bookPath } from "@/features/bookings/paths";
import { formatPrice } from "@/lib/format";

import type { Tour, TourDate } from "../api";
import { bookablePrice } from "../price";
import type { DateChoice } from "../use-chosen-date";
import { DatePicker } from "./DatePicker";

/**
 * The price, the dates and the way to the booking form. A card beside the text on wide screens,
 * and a part of the page on phones, where the button sits in the `BookingBar`.
 */
export function BookingCard({
  tour,
  dates,
  choice,
  canBook,
}: {
  tour: Tour;
  dates: TourDate[] | undefined;
  choice: DateChoice;
  canBook: boolean;
}) {
  const { chosen, missing } = choice;
  const { price, differs } = bookablePrice(tour, dates);
  return (
    <aside
      aria-label="Book this tour"
      // Never taller than the screen, so that the button stays in view. The dates scroll instead.
      className="flex flex-col gap-5 lg:sticky lg:top-20 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:max-h-[max(24rem,calc(100dvh-6rem))] lg:rounded-panel lg:bg-surface lg:p-6 lg:shadow-booking"
    >
      <p className="text-[0.9375rem] text-muted-foreground">
        {differs ? "From " : null}
        <span className="text-[2.125rem] leading-tight font-bold text-accent-text">
          {formatPrice(price, tour.currency)}
        </span>{" "}
        per person
      </p>
      <DatePicker tour={tour} choice={choice} canBook={canBook} />
      {/* Always there, because screen readers only read a status that changes. */}
      <p
        role="status"
        className="rounded-button bg-danger-soft p-3 text-sm font-medium text-danger-hover empty:hidden"
      >
        {missing === "date" && canBook
          ? "That date can't be booked any more. Choose another one."
          : null}
      </p>
      {chosen && canBook ? (
        <div className="grid gap-2.5">
          <Button asChild size="lg" className="w-full max-lg:hidden">
            <Link to={bookPath(tour, chosen.id)}>Request to book</Link>
          </Button>
          <p className="text-sm text-balance text-muted-foreground lg:text-center">
            You don't pay now. The provider answers first.
          </p>
        </div>
      ) : chosen ? (
        <p className="rounded-button bg-surface-muted p-3 text-sm text-muted-foreground">
          Only traveler accounts can book tours.
        </p>
      ) : null}
    </aside>
  );
}
