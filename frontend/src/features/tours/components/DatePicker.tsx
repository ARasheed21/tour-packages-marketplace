import { useQuery } from "@tanstack/react-query";
import { useId, useLayoutEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import { formatClock, formatPlaces, formatPrice, formatSoonDate, zoneCity } from "@/lib/format";

import { type Tour, type TourDate, tourDatesQuery } from "../api";
import { priceOf, pricesDiffer } from "../price";
import { DATES_ID } from "./focus-dates";

const FIRST = 6;
const GRID = "grid grid-cols-2 gap-2.5";

/** The open dates of a tour, soonest first. With `onChoose`, one of those with places is chosen. */
export function DatePicker({
  tour,
  chosen,
  onChoose,
}: {
  tour: Tour;
  chosen: TourDate | null;
  /** Left out for people who can't book. They see the dates without a choice. */
  onChoose: ((id: string) => void) | undefined;
}) {
  const titleId = useId();
  const dates = useQuery(tourDatesQuery(tour.id));
  const nothingOpen = dates.data?.every((date) => date.available_capacity <= 0);
  return (
    <section aria-labelledby={titleId} className="lg:flex lg:min-h-0 lg:flex-col">
      <h2 id={titleId} className="mb-2.5 shrink-0 font-semibold">
        {onChoose && !nothingOpen ? "Choose a date" : "Dates"}
      </h2>
      {dates.isPending ? (
        <div role="status" className={GRID}>
          <span className="sr-only">Loading dates</span>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-23 rounded-[14px]" />
          ))}
        </div>
      ) : dates.isLoadingError ? (
        <LoadError
          title="The dates didn't load"
          error={dates.error}
          retrying={dates.isFetching}
          onRetry={() => void dates.refetch()}
        />
      ) : dates.data.length ? (
        <Dates
          tour={tour}
          dates={dates.data}
          chosen={chosen}
          onChoose={onChoose}
          labelledBy={titleId}
        />
      ) : (
        <p className="rounded-button bg-surface-muted p-3 text-sm text-muted-foreground">
          No dates are open right now.
        </p>
      )}
    </section>
  );
}

function Dates({
  tour,
  dates,
  chosen,
  onChoose,
  labelledBy,
}: {
  tour: Tour;
  dates: TourDate[];
  chosen: TourDate | null;
  onChoose: ((id: string) => void) | undefined;
  labelledBy: string;
}) {
  const [unfolded, setUnfolded] = useState(false);
  const group = useId();
  // Neither the chosen date nor the first one with places is ever among the folded ones.
  const folded = dates.slice(FIRST);
  const all =
    unfolded ||
    folded.some((date) => date.id === chosen?.id) ||
    dates.findIndex((date) => date.available_capacity > 0) >= FIRST;
  const shown = all ? dates : dates.slice(0, FIRST);
  const differ = pricesDiffer(tour, dates);

  // Beside the text the list can scroll. The date that is chosen at the start is in view there.
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const box = list.current;
    const tile = box?.querySelector("input:checked")?.closest("label");
    if (box && tile) box.scrollTop = tile.offsetTop + tile.offsetHeight + 8 - box.clientHeight;
  }, []);

  return (
    <>
      <div
        {...(onChoose ? { role: "radiogroup", "aria-labelledby": labelledBy } : { role: "list" })}
        ref={list}
        id={DATES_ID}
        // The padding keeps the focus ring of the outer tiles from being cut off.
        className={cn(GRID, "relative lg:-m-1.5 lg:min-h-24 lg:overflow-y-auto lg:p-1.5")}
      >
        {shown.map((item) => {
          const { id, date, starts_at, time_zone, available_capacity: places } = item;
          const soldOut = places <= 0;
          const look = cn(
            "grid min-w-0 content-start rounded-[14px] border border-input px-3 py-2.5 text-sm text-muted-foreground",
            soldOut && "border-border bg-surface-muted",
          );
          const content = (
            <>
              <span className="flex items-start justify-between gap-2">
                <time
                  dateTime={date}
                  className={cn("text-[0.9375rem] font-semibold", !soldOut && "text-heading")}
                >
                  {formatSoonDate(date)}
                </time>
                {onChoose ? (
                  <input
                    type="radio"
                    name={group}
                    value={id}
                    checked={id === chosen?.id}
                    disabled={soldOut}
                    onChange={() => onChoose(id)}
                    className="mt-1 size-4 shrink-0 accent-primary focus-visible:outline-none"
                  />
                ) : null}
              </span>{" "}
              <span>{formatClock(starts_at, time_zone)}</span>{" "}
              {differ ? (
                <span className="font-semibold text-foreground">
                  {formatPrice(priceOf(tour, item), tour.currency)}
                </span>
              ) : null}{" "}
              <span className={cn("font-medium", !soldOut && "text-accent-text")}>
                {formatPlaces(places)}
              </span>
            </>
          );
          return onChoose ? (
            <label
              key={id}
              className={cn(
                look,
                "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring",
                !soldOut &&
                  "cursor-pointer transition-colors hover:border-primary has-checked:border-primary has-checked:bg-primary-soft has-checked:ring-1 has-checked:ring-primary",
              )}
            >
              {content}
            </label>
          ) : (
            <div key={id} role="listitem" className={look}>
              {content}
            </div>
          );
        })}
      </div>
      <p className="mt-2.5 text-sm text-muted-foreground">
        Start times are {zoneCity(dates[0]?.time_zone ?? "UTC")} time, where the tour happens.
      </p>
      {dates.length > FIRST && !all ? (
        <Button variant="link" className="mt-1 min-h-11" onClick={() => setUnfolded(true)}>
          Show all {dates.length} dates
        </Button>
      ) : null}
    </>
  );
}
