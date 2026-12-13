import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import { formatDate, formatPlaces } from "@/lib/format";

import { tourDatesQuery } from "../api";

const FIRST = 6;

/** The open dates of a tour, soonest first, with the places left on each. */
export function TourDates({ tourId }: { tourId: string }) {
  const dates = useQuery(tourDatesQuery(tourId));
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
  const shown = all ? dates.data : dates.data.slice(0, FIRST);
  return (
    <>
      <ul className={cn("grid gap-2", all && "max-h-96 overflow-y-auto")}>
        {shown.map(({ id, date, available_capacity: places }) => (
          <li
            key={id}
            className={cn(
              "flex items-center justify-between gap-3 rounded-button border border-border px-3 py-2.5 text-sm",
              places === 0 && "bg-surface-muted text-muted-foreground",
            )}
          >
            <time dateTime={date} className="font-medium">
              {formatDate(date)}
            </time>
            <span className={cn("shrink-0", places > 0 && "text-accent-text")}>
              {formatPlaces(places)}
            </span>
          </li>
        ))}
      </ul>
      {dates.data.length > FIRST && !all ? (
        <Button variant="link" className="mt-2" onClick={() => setAll(true)}>
          Show all {dates.data.length} dates
        </Button>
      ) : null}
    </>
  );
}
