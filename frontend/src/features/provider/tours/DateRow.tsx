import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";

import { errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";
import { formatClock, formatDate, formatPrice, zoneCity } from "@/lib/format";

import { type DatePrice, type OwnDate, type OwnTour, updateDate } from "../api";
import { providerBookingsPath } from "../paths";
import { placesSchema, startTimeSchema } from "./date-fields";
import { priceField } from "./price-field";
import { PriceSuggestion } from "./PriceSuggestion";
import { isLowerPrice } from "./schema";
import { LowerPrice } from "./TourPrice";
import { useKeepDate } from "./use-keep-date";

/** One date: how full it is and what it costs, with its changes behind one button. */
export function DateRow({
  tour,
  date,
  editable,
  columns,
  suggestion = null,
}: {
  tour: OwnTour;
  date: OwnDate;
  editable: boolean;
  /** Date, state, places and price, then the suggestion if there are any, and the button. */
  columns: string;
  suggestion?: DatePrice | null;
}) {
  const keep = useKeepDate();
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["provider"] });
  const [changing, setChanging] = useState(false);
  const actions = useId();
  const open = date.status === "open";
  const clock = formatClock(date.starts_at, date.time_zone);
  const name = `${formatDate(date.date)}, ${clock}`;
  const movable = date.reserved_capacity === 0;
  const toggle = useMutation({
    mutationFn: () => updateDate(date.id, { status: open ? "closed" : "open" }),
    onSuccess: keep,
    onError: refresh,
  });
  const own = date.price_per_person ?? null;
  // From the tour itself, which is newer than the dates after its price has changed.
  const price = own ?? tour.price_per_person;
  const money = (amount: string) => formatPrice(amount, tour.currency);
  const lowers = (next: string) => date.reserved_capacity > 0 && isLowerPrice(next, price);
  const state = !open ? "Closed" : date.available_capacity > 0 ? "Open" : "Full";
  return (
    <li className="text-sm">
      <div
        className={cn(
          "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3.5 sm:px-5 @4xl:py-2.5",
          columns,
        )}
      >
        <p className={cn("text-[0.9375rem] font-semibold", !open && "text-muted-foreground")}>
          {formatDate(date.date)}
          <span className="@4xl:hidden">, </span>
          <span className="font-normal text-muted-foreground @4xl:block">{clock}</span>
        </p>
        <span
          className={cn(
            "justify-self-start rounded-full px-2.5 py-0.5 text-xs font-semibold",
            state === "Open" && "bg-success-soft text-success",
            state === "Full" && "bg-primary-soft text-primary",
            state === "Closed" && "bg-surface-muted text-muted-foreground",
          )}
        >
          {state}
        </span>
        <div className="@max-4xl:col-span-2">
          <div aria-hidden className="h-1.5 max-w-40 overflow-hidden rounded-full bg-border-strong">
            <div
              className="h-full rounded-full bg-accent-deep"
              style={{ width: `${Math.min(100, (date.reserved_capacity / date.capacity) * 100)}%` }}
            />
          </div>
          <p className="mt-1 text-muted-foreground">
            {date.reserved_capacity} of {date.capacity} places taken
            {date.reserved_capacity > 0 ? (
              <>
                {". "}
                <Link
                  to={providerBookingsPath({ tour: date.tour_id, date: date.date })}
                  aria-label={`Bookings on ${name}`}
                  className="font-semibold text-primary underline-offset-4 hover:underline"
                >
                  See bookings
                </Link>
              </>
            ) : null}
          </p>
        </div>
        <p className="@max-4xl:col-span-2">
          {price === null ? (
            "No price yet"
          ) : (
            <>
              <span className="font-semibold">{money(price)}</span> per person
              {own === null ? ", the tour's price" : ""}
            </>
          )}
        </p>
        {editable ? (
          <>
            <div className="min-w-0 @max-4xl:col-span-2 @max-4xl:has-[>div:empty]:hidden">
              <PriceSuggestion
                name={name}
                item={suggestion}
                price={price}
                currency={tour.currency}
                lowers={lowers}
                onUsed={keep}
              />
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="justify-self-start @4xl:justify-self-end"
              aria-expanded={changing}
              aria-controls={actions}
              aria-label={`Change ${name}`}
              onClick={() => setChanging(!changing)}
            >
              Change
              <ChevronDown
                className={cn("transition-transform", changing && "rotate-180")}
                aria-hidden
              />
            </Button>
          </>
        ) : null}
      </div>
      {toggle.isError ? (
        <p role="alert" className="px-4 pb-3 font-medium text-danger sm:px-5">
          {errorMessage(toggle.error)}
        </p>
      ) : null}
      {editable ? (
        <div id={actions} hidden={!changing} className="bg-surface-muted px-4 py-3 sm:px-5">
          <div className="flex flex-wrap gap-2">
            <ActionDialog
              label="Change places"
              confirmLabel="Save places"
              button={{ size: "sm", variant: "outline", "aria-label": `Change places on ${name}` }}
              title="Change places"
              description={`${name}. ${date.reserved_capacity} places are taken, including requests that wait for your answer.`}
              field={{
                name: "capacity",
                label: "Places",
                initial: String(date.capacity),
                schema: placesSchema(date.reserved_capacity),
                input: <Input inputMode="numeric" autoComplete="off" />,
              }}
              run={async (capacity) => keep(await updateDate(date.id, { capacity }))}
              onRefused={refresh}
            />
            <ActionDialog
              label="Change price"
              confirmLabel="Save price"
              button={{ size: "sm", variant: "outline", "aria-label": `Change price of ${name}` }}
              title="Change price"
              description={`${name}. Only this date gets the new price.`}
              notice={(typed) => (lowers(typed) ? <LowerPrice /> : null)}
              field={priceField(price)}
              run={async (price_per_person) =>
                keep(await updateDate(date.id, { price_per_person }))
              }
              onRefused={refresh}
            />
            <ActionDialog
              label="Use the tour's price"
              confirmLabel={
                tour.price_per_person ? `Use ${money(tour.price_per_person)}` : "Use it"
              }
              button={{
                size: "sm",
                variant: "outline",
                "aria-label": `Use the tour's price on ${name}`,
              }}
              offered={own !== null}
              title="Use the tour's price?"
              description={`${name}. It then costs what the tour costs, also when that changes. Bookings you already have keep their price.`}
              notice={
                tour.price_per_person && lowers(tour.price_per_person) ? <LowerPrice /> : undefined
              }
              run={async () => keep(await updateDate(date.id, { price_per_person: null }))}
              onRefused={refresh}
            />
            {movable ? (
              <ActionDialog
                label="Change start time"
                confirmLabel="Save start time"
                button={{
                  size: "sm",
                  variant: "outline",
                  "aria-label": `Change start time on ${name}`,
                }}
                title="Change start time"
                description={`${formatDate(date.date)}, on the tour's clock (${zoneCity(date.time_zone)} time).`}
                field={{
                  name: "start_time",
                  label: "Start time",
                  initial: date.start_time,
                  schema: startTimeSchema,
                  input: <Input type="time" step={60} />,
                }}
                run={async (start_time) => keep(await updateDate(date.id, { start_time }))}
                onRefused={refresh}
              />
            ) : null}
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="text-primary"
              aria-label={open ? `Close date ${name}` : `Open ${name} again`}
              title={
                open
                  ? "Travelers can't ask for places on this date. Bookings you have stay."
                  : "Travelers can ask for places on this date again."
              }
              // Not `disabled`, which would drop the keyboard focus.
              aria-busy={toggle.isPending || undefined}
              onClick={() => {
                if (!toggle.isPending) toggle.mutate();
              }}
            >
              {open ? "Close date" : "Open again"}
            </Button>
          </div>
        </div>
      ) : null}
    </li>
  );
}
