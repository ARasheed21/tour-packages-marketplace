import { useQuery } from "@tanstack/react-query";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Select } from "@/components/ui/select";
import { LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import {
  formatClock,
  formatMonth,
  formatPlaces,
  formatPrice,
  formatSoonDate,
  zoneCity,
} from "@/lib/format";

import { type Tour, type TourDate, tourDatesQuery } from "../api";
import { priceOf, pricesDiffer } from "../price";
import type { DateChoice, MonthOption } from "../use-chosen-date";
import { DATES_ID } from "./focus-dates";

const FIRST = 6;
const LIST = "grid gap-2";

/** A month, and below it its dates as a list, soonest first. One with places can be chosen. */
export function DatePicker({
  tour,
  choice: { months, shown, chosen, missing, choose, chooseMonth },
  canBook,
}: {
  tour: Tour;
  choice: DateChoice;
  /** People who can't book see the dates without a choice. */
  canBook: boolean;
}) {
  const titleId = useId();
  const dates = useQuery(tourDatesQuery(tour.id));
  const nothingOpen = dates.data && !months.some((month) => month.open);
  return (
    <section id={DATES_ID} aria-labelledby={titleId} className="lg:flex lg:min-h-0 lg:flex-col">
      <h2 id={titleId} className="mb-2.5 shrink-0 font-semibold">
        {canBook && !nothingOpen ? "Choose a date" : "Dates"}
      </h2>
      {dates.isPending ? (
        <div role="status" className={LIST}>
          <span className="sr-only">Loading dates</span>
          <Skeleton className="mb-1.5 h-18 rounded-button" />
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-16 rounded-[14px]" />
          ))}
        </div>
      ) : dates.isLoadingError ? (
        <LoadError
          title="The dates didn't load"
          error={dates.error}
          retrying={dates.isFetching}
          onRetry={() => void dates.refetch()}
        />
      ) : shown ? (
        <>
          <FormField label="Month" className="shrink-0">
            <Select value={shown.month} onChange={(event) => chooseMonth(event.target.value)}>
              {months.map((option) => (
                <option key={option.month} value={option.month}>
                  {monthLabel(option)}
                </option>
              ))}
            </Select>
          </FormField>
          {/* Read aloud when another month is chosen. */}
          <p aria-live="polite" className="mt-2 mb-2.5 shrink-0 text-sm text-muted-foreground">
            {summary(shown)}
            {missing && !shown.open ? " Choose another month." : null}
          </p>
          {shown.dates.length ? (
            <Dates
              key={shown.month}
              tour={tour}
              dates={shown.dates}
              differ={pricesDiffer(tour, dates.data)}
              chosen={chosen}
              onChoose={canBook ? choose : undefined}
              labelledBy={titleId}
            />
          ) : null}
        </>
      ) : (
        <p className="rounded-button bg-surface-muted p-3 text-sm text-muted-foreground">
          No dates are open right now.
        </p>
      )}
    </section>
  );
}

function monthLabel({ month, dates, open }: MonthOption): string {
  if (open) return formatMonth(month);
  return `${formatMonth(month)} (${dates.length ? "sold out" : "no dates"})`;
}

function summary({ month, dates, open }: MonthOption): string {
  const name = formatMonth(month);
  if (dates.length === 0) return `No dates in ${name}.`;
  if (!open) return `${name} is sold out.`;
  return dates.length === 1 ? `1 date in ${name}` : `${dates.length} dates in ${name}`;
}

function Dates({
  tour,
  dates,
  differ,
  chosen,
  onChoose,
  labelledBy,
}: {
  tour: Tour;
  dates: TourDate[];
  /** Whether the tour's dates have different prices. Then each names its own. */
  differ: boolean;
  chosen: TourDate | null;
  onChoose: ((id: string) => void) | undefined;
  labelledBy: string;
}) {
  const group = useId();
  // Neither the chosen date nor the first one with places is ever among the folded ones.
  const folded = dates.slice(FIRST);
  const needsAll =
    folded.some((date) => date.id === chosen?.id) ||
    dates.findIndex((date) => date.available_capacity > 0) >= FIRST;
  // Once all are there, they stay.
  const [unfolded, setUnfolded] = useState(needsAll);
  if (needsAll && !unfolded) setUnfolded(true);
  const all = unfolded || needsAll;
  const visible = all ? dates : dates.slice(0, FIRST);

  // Beside the text the list can scroll. The date that is chosen at the start is in view there.
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const box = list.current;
    const row = box?.querySelector("input:checked")?.closest("label");
    if (box && row) box.scrollTop = row.offsetTop + row.offsetHeight + 8 - box.clientHeight;
  }, []);

  // The button is gone once it is pressed. The keyboard carries on at the dates it brought.
  const showAll = () => {
    flushSync(() => setUnfolded(true));
    const added = [...(list.current?.querySelectorAll("input") ?? [])].slice(FIRST);
    added.find((input) => !input.disabled)?.focus({ preventScroll: true });
  };

  return (
    <>
      <div
        {...(onChoose ? { role: "radiogroup", "aria-labelledby": labelledBy } : { role: "list" })}
        ref={list}
        // The padding keeps the focus ring of the outer rows from being cut off.
        className={cn(LIST, "relative lg:-m-1.5 lg:min-h-24 lg:overflow-y-auto lg:p-1.5")}
      >
        {visible.map((item) => {
          const { id, date, starts_at, time_zone, available_capacity: places } = item;
          const soldOut = places <= 0;
          const look = cn(
            "flex min-w-0 items-center gap-3 rounded-[14px] border border-input px-3.5 py-2.5 text-sm text-muted-foreground",
            soldOut && "border-border bg-surface-muted",
          );
          const content = (
            <>
              {onChoose ? (
                <input
                  type="radio"
                  name={group}
                  value={id}
                  checked={id === chosen?.id}
                  disabled={soldOut}
                  onChange={() => onChoose(id)}
                  className="size-4 shrink-0 accent-primary focus-visible:outline-none"
                />
              ) : null}
              <span className="min-w-0 flex-1">
                <time
                  dateTime={date}
                  className={cn("block text-[0.9375rem] font-semibold", !soldOut && "text-heading")}
                >
                  {formatSoonDate(date)}
                </time>{" "}
                {formatClock(starts_at, time_zone)}
              </span>{" "}
              <span className="shrink-0 text-right">
                {differ ? (
                  <span className="block text-[0.9375rem] font-semibold text-foreground">
                    {formatPrice(priceOf(tour, item), tour.currency)}
                  </span>
                ) : null}{" "}
                <span className={cn("font-medium", !soldOut && "text-accent-text")}>
                  {formatPlaces(places)}
                </span>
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
      <p className="mt-2.5 shrink-0 text-sm text-muted-foreground">
        Start times are {zoneCity(dates[0]?.time_zone ?? "UTC")} time, where the tour happens.
      </p>
      {!all && folded.length > 0 ? (
        <Button variant="link" className="mt-1 min-h-11 shrink-0 self-start" onClick={showAll}>
          Show all {dates.length} dates
        </Button>
      ) : null}
    </>
  );
}
