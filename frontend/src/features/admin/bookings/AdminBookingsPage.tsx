import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { FilterTabs } from "@/components/ui/filter-tabs";
import { type Columns, ListPanel } from "@/components/ui/list-panel";
import type { BookingStatus } from "@/features/bookings/api";
import { BookingLine } from "@/features/bookings/components/BookingLine";
import { STATUSES } from "@/features/bookings/status";
import { CANCELLED_BY } from "@/features/cancellation/terms";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  type BookingFilter,
  bookingsQuery,
  type Canceller,
  providerQuery,
  tourQuery,
  userQuery,
} from "../api";
import { AdminList } from "../components/AdminList";
import { DayRange, FilterBar, NarrowedTo, SelectFilter } from "../components/Filters";
import { listPath, onePath } from "../paths";
import { ADMIN_STATUS_LABEL } from "./status";
import { useFilters } from "../use-filters";

const CANCELLERS: readonly Canceller[] = ["traveler", "provider", "admin", "system"];

/** The states with a tab of their own. The others are under "More states". */
const MAIN: readonly BookingStatus[] = ["pending", "accepted", "completed"];

const BOOKING_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[9rem_minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_6.5rem_5.5rem_minmax(0,1.35fr)_1rem]",
  heads: ["Trip", "Tour", "Traveler", "Provider", "People", "Total", "State"],
};

export function AdminBookingsPage() {
  useDocumentTitle("Bookings");
  const { pathWith, oneOf, id, day } = useFilters();
  const filter: BookingFilter = {
    status: oneOf("status", STATUSES),
    provider: id("provider"),
    traveler: id("traveler"),
    tour: id("tour"),
    from: day("from"),
    to: day("to"),
    cancelledBy: oneOf("by", CANCELLERS),
    held: oneOf("held", ["1"]) !== null,
  };
  const link = (status: BookingStatus | null) => ({
    to: pathWith({
      status,
      held: null,
      by: status === "cancelled" ? (filter.cancelledBy ?? null) : null,
    }),
    text: status ? ADMIN_STATUS_LABEL[status] : "All",
    current: status === filter.status && !filter.held,
  });
  return (
    <DashboardShell title="Bookings" description="Every request and trip, newest first.">
      <OfOne filter={filter} all={pathWith({ provider: null, traveler: null, tour: null })} />
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter bookings"
          links={[
            ...[null, ...MAIN].map(link),
            {
              to: pathWith({ status: null, held: "1", by: null }),
              text: "Needs attention",
              current: filter.held === true,
            },
          ]}
          more={STATUSES.filter((status) => !MAIN.includes(status)).map(link)}
        />
        <FilterBar>
          <DayRange
            labels={["Tour date from", "Tour date until"]}
            from={filter.from}
            to={filter.to}
          />
          <SelectFilter
            name="by"
            label="Cancelled by"
            value={filter.cancelledBy ?? null}
            options={CANCELLERS.map((who) => [who, CANCELLED_BY[who] ?? who])}
            all="Anyone"
            also={{ status: "cancelled", held: null }}
          />
        </FilterBar>
        <AdminList
          columns={BOOKING_COLUMNS}
          query={useInfiniteQuery(bookingsQuery(filter))}
          what={["booking", "bookings"]}
          narrowed={Object.values(filter).some(Boolean)}
          all={listPath("bookings")}
          none="Bookings show up here once a traveler asks for places on a tour."
        >
          {(booking) => (
            <BookingLine
              booking={booking}
              columns={BOOKING_COLUMNS}
              to={onePath("bookings", booking.id)}
              traveler={booking.contact_name}
              provider={booking.provider.business_name}
              statusLabel={ADMIN_STATUS_LABEL[booking.status]}
            />
          )}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

/** Whose bookings these are, when somebody came from a tour, a provider or a traveler. */
function OfOne({
  filter: { tour, provider, traveler },
  all,
}: {
  filter: BookingFilter;
  all: string;
}) {
  const tours = useQuery({ ...tourQuery(tour ?? ""), enabled: tour !== null });
  const providers = useQuery({ ...providerQuery(provider ?? ""), enabled: provider !== null });
  const users = useQuery({ ...userQuery(traveler ?? ""), enabled: traveler !== null });
  const names = [
    tour && (tours.data?.title ?? "one tour"),
    provider && (providers.data?.business_name ?? "one provider"),
    traveler && (users.data?.name ?? "one traveler"),
  ].filter(Boolean);
  return names.length ? (
    <NarrowedTo to={all}>{`Bookings of ${names.join(", ")}`}</NarrowedTo>
  ) : null;
}
