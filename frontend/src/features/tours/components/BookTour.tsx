import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { bookPath } from "@/features/bookings/paths";

import { type Tour, tourDatesQuery } from "../api";
import { useCanBook } from "../use-can-book";

/** The way to the booking form, when there is a date to ask for. */
export function BookTour({ tour }: { tour: Tour }) {
  const dates = useQuery(tourDatesQuery(tour.id));
  const canBook = useCanBook();

  if (!dates.data?.some((date) => date.available_capacity > 0)) return null;
  if (!canBook) {
    return (
      <p className="mt-4 rounded-button bg-surface-muted p-3 text-sm text-muted-foreground">
        Only traveler accounts can book tours.
      </p>
    );
  }
  return (
    <div className="mt-4">
      <Button asChild size="lg" className="w-full">
        <Link to={bookPath(tour)}>Request to book</Link>
      </Button>
      <p className="mt-2 text-center text-sm text-balance text-muted-foreground">
        You don't pay here. The provider answers first.
      </p>
    </div>
  );
}
