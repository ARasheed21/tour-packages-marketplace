import type { ReactNode } from "react";

import { Cell, CellGroup, type Columns, ListRow } from "@/components/ui/list-panel";
import {
  formatClock,
  formatDate,
  formatPrice,
  formatStartTime,
  formatTravelers,
} from "@/lib/format";

import type { Booking } from "../api";
import { DateLeaf } from "./DateLeaf";
import { StatusBadge } from "./StatusBadge";

type Shown = Pick<
  Booking,
  | "status"
  | "date"
  | "starts_at"
  | "time_zone"
  | "tour"
  | "number_of_travelers"
  | "total_price"
  | "currency"
>;

/** One booking in a list of the provider or of our team. Travelers see a BookingCard. */
export function BookingLine({
  booking,
  to,
  traveler,
  provider,
  statusLabel,
  next,
  columns,
  heading,
}: {
  booking: Shown;
  to: string;
  traveler: string;
  /** For our team, which sees the bookings of all providers. */
  provider?: string;
  /** Null where something else says it. */
  statusLabel: string | null;
  /** What comes next, beside the state. */
  next?: ReactNode;
  /** Trip, tour, traveler, provider if there is one, people, total, state. */
  columns?: Columns;
  heading?: "h2" | "h3";
}) {
  const over = booking.status === "cancelled" || booking.status === "rejected";
  const { starts_at: start, time_zone: zone } = booking;
  return (
    <ListRow
      columns={columns}
      heading={heading}
      to={to}
      title={booking.tour.title}
      lead={
        <>
          <div className={columns && "@4xl:hidden"}>
            <DateLeaf date={booking.date} faded={over} />
          </div>
          {columns ? (
            <p className="hidden @4xl:block">
              <span className="font-medium">{formatDate(booking.date)}</span>
              <span className="block text-xs text-muted-foreground">
                {formatClock(start, zone)}
              </span>
            </p>
          ) : null}
        </>
      }
      end={
        <>
          {statusLabel === null ? null : (
            <StatusBadge status={booking.status} label={statusLabel} />
          )}
          {next}
        </>
      }
    >
      <Cell>{traveler}</Cell>
      {provider === undefined ? null : <Cell tone="muted">{provider}</Cell>}
      <Cell tone="muted" className="@4xl:hidden">
        Starts {formatStartTime(start, zone)}
      </Cell>
      <CellGroup>
        <Cell>{formatTravelers(booking.number_of_travelers)}</Cell>
        <Cell tone="strong">{formatPrice(booking.total_price, booking.currency)}</Cell>
      </CellGroup>
    </ListRow>
  );
}
