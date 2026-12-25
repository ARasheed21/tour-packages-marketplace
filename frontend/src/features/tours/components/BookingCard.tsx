import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { bookPath } from "@/features/bookings/paths";
import { formatPrice } from "@/lib/format";

import type { Tour, TourDate } from "../api";
import { bookablePrice } from "../price";
import { DatePicker } from "./DatePicker";

/**
 * The price, the dates and the way to the booking form. A card beside the text on wide screens,
 * and a part of the page on phones, where the button sits in the `BookingBar`.
 */
export function BookingCard({
  tour,
  dates,
  chosen,
  canBook,
  onChoose,
}: {
  tour: Tour;
  dates: TourDate[] | undefined;
  chosen: TourDate | null;
  canBook: boolean;
  onChoose: (id: string) => void;
}) {
  const { price, differs } = bookablePrice(tour, dates);
  return (
    <aside
      aria-label="Book this tour"
      className="grid gap-5 lg:sticky lg:top-20 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:rounded-panel lg:bg-surface lg:p-6 lg:shadow-booking"
    >
      <p className="text-[0.9375rem] text-muted-foreground">
        {differs ? "From " : null}
        <span className="text-[2.125rem] leading-tight font-bold text-accent-text">
          {formatPrice(price, tour.currency)}
        </span>{" "}
        per person
      </p>
      <DatePicker tour={tour} chosen={chosen} onChoose={canBook ? onChoose : undefined} />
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
