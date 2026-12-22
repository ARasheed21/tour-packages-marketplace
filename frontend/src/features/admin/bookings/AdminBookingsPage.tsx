import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { FilterLinks } from "@/components/ui/filter-links";
import { BookingRow } from "@/features/bookings/components/BookingCard";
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
  return (
    <DashboardShell title="Bookings" description="Every request and trip, newest first.">
      <OfOne filter={filter} all={pathWith({ provider: null, traveler: null, tour: null })} />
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
      <FilterLinks
        label="Filter bookings"
        links={[
          ...[null, ...STATUSES].map((status) => ({
            to: pathWith({
              status,
              held: null,
              by: status === "cancelled" ? (filter.cancelledBy ?? null) : null,
            }),
            text: status ? ADMIN_STATUS_LABEL[status] : "All",
            current: status === filter.status && !filter.held,
          })),
          {
            to: pathWith({ status: null, held: "1", by: null }),
            text: "Needs attention",
            current: filter.held === true,
          },
        ]}
      />
      <AdminList
        query={useInfiniteQuery(bookingsQuery(filter))}
        what={["booking", "bookings"]}
        narrowed={Object.values(filter).some(Boolean)}
        all={listPath("bookings")}
        none="Bookings show up here once a traveler asks for places on a tour."
      >
        {(booking) => (
          <BookingRow
            booking={booking}
            to={onePath("bookings", booking.id)}
            statusLabel={ADMIN_STATUS_LABEL[booking.status]}
            who={`${booking.contact_name}, with ${booking.provider.business_name}`}
          />
        )}
      </AdminList>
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
