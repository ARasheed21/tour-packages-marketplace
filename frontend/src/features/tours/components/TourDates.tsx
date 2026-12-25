import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { LoadError, Skeleton } from "@/components/ui/states";
import { bookPath } from "@/features/bookings/paths";
import { cn } from "@/lib/cn";
import { formatClock, formatPlaces, formatPrice, formatSoonDate, zoneCity } from "@/lib/format";

import { type Tour, tourDatesQuery } from "../api";
import { priceOf, pricesDiffer } from "../price";
import { useCanBook } from "../use-can-book";

const FIRST = 6;

/** The open dates of a tour, soonest first. A date with places left leads to the booking form. */
export function TourDates({ tour }: { tour: Tour }) {
  const dates = useQuery(tourDatesQuery(tour.id));
  const canBook = useCanBook();
  const [all, setAll] = useState(false);

  if (dates.isPending) {
    return (
      <div role="status" className="grid gap-2">
        <span className="sr-only">Loading dates</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-11" />
        ))}
      </div>
    );
  }
  if (dates.isLoadingError) {
    return (
      <LoadError
        title="The dates didn't load"
        error={dates.error}
        retrying={dates.isFetching}
        onRetry={() => void dates.refetch()}
      />
    );
  }
  if (dates.data.length === 0) {
    return (
      <p className="rounded-button bg-surface-muted p-3 text-sm text-muted-foreground">
        No dates are open right now.
      </p>
    );
  }
  const differ = pricesDiffer(tour, dates.data);
  const shown = all ? dates.data : dates.data.slice(0, FIRST);
  return (
    <>
      <ul className={cn("grid gap-2", all && "max-h-96 overflow-y-auto")}>
        {shown.map((item) => {
          const { id, date, starts_at, time_zone, available_capacity: places } = item;
          const row =
            "flex items-center gap-3 rounded-button border border-border px-3 py-2.5 text-sm";
          const text = (
            <>
              <time dateTime={date} className="font-medium">
                {formatSoonDate(date)}
              </time>
              <span className="text-muted-foreground">{formatClock(starts_at, time_zone)}</span>
              <span className="ml-auto grid shrink-0 justify-items-end">
                {differ ? (
                  <span className="font-semibold">
                    {formatPrice(priceOf(tour, item), tour.currency)}
                  </span>
                ) : null}
                <span className={cn(places > 0 && "text-accent-text")}>{formatPlaces(places)}</span>
              </span>
            </>
          );
          return (
            <li key={id}>
              {places > 0 && canBook ? (
                <Link
                  to={bookPath(tour, id)}
                  className={cn(
                    row,
                    "pr-2 transition-colors hover:border-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:-outline-offset-2",
                  )}
                >
                  {text}
                  <ChevronRight className="-ml-1 size-4 shrink-0 text-primary" aria-hidden />
                </Link>
              ) : (
                <div className={cn(row, places === 0 && "bg-surface-muted text-muted-foreground")}>
                  {text}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-sm text-muted-foreground">
        Start times are {zoneCity(dates.data[0]?.time_zone ?? "UTC")} time, where the tour happens.
      </p>
      {dates.data.length > FIRST && !all ? (
        <Button variant="link" className="mt-2" onClick={() => setAll(true)}>
          Show all {dates.data.length} dates
        </Button>
      ) : null}
    </>
  );
}
